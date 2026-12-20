"""Run the shipped browser code against deterministic device snapshots in Chromium."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from pathlib import Path
from threading import Thread
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from settings import PAGE


def browser(tmp_path, scenario):
    # Keep the real DOM, input events and fetch responses. Drive the refresh
    # timer ourselves so disconnects do not depend on wall-clock timing.
    setup = """
    const first = '001122aabbcc', second = 'aabbcc001122';
    const state = {device_id:first, battery_seconds:30, usb_seconds:0,
                   battery_default:30, usb_default:0, power_mode:0, saved:true};
    const other = {...state, device_id:second, battery_seconds:120};
    let snapshot = {}, poll, puts = [], reply;
    const ready = new Promise(resolve => {
      window.setTimeout = (fn, ms) => { if (ms === 5000) { poll = fn; resolve(); } };
    });
    window.fetch = async (url, options) => {
      if (options.method === 'PUT') {
        puts.push([url, JSON.parse(options.body)]);
        return reply();
      }
      if (!snapshot) throw Error('Gateway unavailable');
      return Response.json(snapshot);
    };
    function check(ok, message) { if (!ok) throw Error(message); }
    function edit(value) {
      el('battery').value = value;
      el('battery').dispatchEvent(new Event('input', {bubbles:true}));
    }
    """
    script = """
    window.addEventListener('load', async () => {
      try {
        await ready;
        SCENARIO
        navigator.sendBeacon('/result', 'PASS');
      } catch (e) { navigator.sendBeacon('/result', 'FAIL ' + e); }
    });
    """.replace('SCENARIO', scenario)
    html = PAGE.replace('<script>', '<script>' + setup).replace('</script>', script + '</script>')
    results = Queue()

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/controller/settings':
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(html.encode())

        def do_POST(self):
            result = self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(204)
            self.end_headers()
            results.put(result.decode())

    chrome = shutil.which('google-chrome') or shutil.which('chromium')
    assert chrome, 'Install Chromium or Google Chrome to test the gateway settings page'
    with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}/controller/settings'
        with subprocess.Popen([chrome, '--headless', '--disable-gpu', '--disable-background-networking',
                               '--user-data-dir=' + str(tmp_path / 'profile'), url]) as process:
            try:
                assert results.get(timeout=15) == 'PASS'
            finally:
                process.terminate()
                server.shutdown()
                thread.join()


def test_settings_availability(tmp_path):
    browser(tmp_path, """
        check(el('save').disabled && !selected, 'no controller');
        snapshot = {[first]:state, [second]:other};
        await poll();
        check(selected === first && el('battery').value === '30', 'first controller');
        edit(67);
        snapshot = {[second]:other};
        await poll();
        check(el('connection').textContent.includes('disconnected'), 'offline status');
        check(el('device').value === first && el('save').disabled && el('reset').disabled,
              'no automatic switch or write');
        snapshot = null;
        await poll();
        check(el('connection').textContent.includes('Reconnecting'), 'gateway offline');
        snapshot = {[second]:other, [first]:state};
        await poll();
        check(el('connection').textContent === 'Connected' && !el('save').disabled, 'reconnected');
        check(el('device').value === first && el('battery').value === '67', 'draft retained');
        check(puts.length === 0, 'no automatic save');
    """)


def test_save_targets_original_controller(tmp_path):
    browser(tmp_path, """
        snapshot = {[first]:state, [second]:other};
        await poll();
        edit(67);
        let finish;
        reply = () => new Promise(resolve => { finish = resolve; });
        const saving = save(false);
        check(el('status').textContent.includes('Saving on ' + first), 'pending');
        for (const id of ['device','battery','usb','mode','save','reset']) {
          check(el(id).disabled, 'locked ' + id);
        }
        el('device').value = second;
        el('device').onchange();
        await save(false);
        await poll();
        check(puts.length === 1 && puts[0][0] === '/controller/settings/api/' + first,
              'single write to first');
        check(puts[0][1].battery_seconds === 67, 'submitted draft');
        finish(Response.json({...state, battery_seconds:67}));
        await saving;
        check(!dirty && !el('save').disabled && selected === first, 'unlocked');
        check(el('status').textContent === 'Saved on device ' + first + '.', 'confirmed');
        check(devices[second].battery_seconds === 120, 'other device unchanged');
    """)


def test_uncertain_outcomes_and_explicit_retry(tmp_path):
    browser(tmp_path, """
        snapshot = {[first]:state};
        await poll();
        edit(68);
        for (const attempt of [
          () => Response.json(other),
          () => Response.json({...state, saved:false}),
          () => Response.json({error:'Save unconfirmed'}, {status:504}),
          () => { throw new DOMException('Timeout', 'TimeoutError'); }
        ]) {
          reply = attempt;
          await save(false);
          check(el('status').textContent.startsWith('Save unconfirmed'), 'unknown outcome');
          await poll();
          check(dirty && el('battery').value === '68', 'draft preserved');
        }
        reply = () => Response.json({error:'Device could not save settings'}, {status:502});
        await save(false);
        check(el('status').textContent.startsWith('Save failed'), 'explicit failure');
        check(puts.length === 5 && !el('save').disabled, 'no automatic retry');
        reply = () => Response.json({...state, battery_seconds:68});
        await save(false);
        check(!dirty && puts.length === 6 && el('battery').value === '68', 'manual retry');
    """)


def test_discard_confirmation(tmp_path):
    browser(tmp_path, """
        snapshot = {[first]:state, [second]:other};
        await poll();
        edit(61);
        window.confirm = () => false;
        await save(true);
        el('device').value = second;
        el('device').onchange();
        check(puts.length === 0 && el('device').value === first && el('battery').value === '61',
              'cancel reset and switch');
        check(!window.dispatchEvent(new Event('beforeunload', {cancelable:true})), 'leave warning');
        window.confirm = () => true;
        el('device').value = second;
        el('device').onchange();
        check(!dirty && el('battery').value === '120', 'approved switch');
        edit(77);
        reply = () => Response.json(other);
        await save(true);
        check(puts[0][1].battery_seconds === -1 && puts[0][1].usb_seconds === -1, 'reset');
        check(!dirty && el('battery').value === '120', 'reset confirmed');
    """)
