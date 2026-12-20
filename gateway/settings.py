"""Live per-device preferences. Devices own persistence; offline writes are rejected."""
import asyncio
import json
import re
import uuid
from urllib.parse import urlsplit
from aiohttp import web

PAGE = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Controller settings</title>
<style>body{font:18px system-ui;background:#101c18;color:#eee;max-width:560px;margin:24px auto;padding:16px}label{display:block;margin:20px 0}input,select,button{font:inherit;padding:12px;max-width:100%;box-sizing:border-box}input,select{display:block;width:100%}button{margin:8px 8px 0 0}p{line-height:1.5}</style>
<h1>Controller settings</h1><p><a style="color:#8edbb1" href="settings/providers" id="provider-icons-link">Manage provider icons</a></p><p>Settings are saved on the selected device. Auto currently uses the battery timeout because USB detection is unavailable.</p>
<label>Controller<select id="device" disabled></select></label>
<p id="connection" role="status">Connecting…</p><p id="defaults"></p>
<form id="form"><label>Battery timeout (seconds)<input id="battery" type="number" min="0" max="86400" required></label><label>USB / external timeout (seconds)<input id="usb" type="number" min="0" max="86400" required></label><p>0 means always on.</p><label>Power mode<select id="mode"><option value="0">Auto (unknown: battery)</option><option value="1">Battery</option><option value="2">USB / external</option></select></label><button id="save" disabled>Save</button><button disabled id="reset" type="button">Reset defaults</button></form><p id="status" role="status"></p>
<script>
const base = location.pathname.replace(/\/$/, '');
const el = id => document.getElementById(id);
el('provider-icons-link').href = base + '/providers';

let devices = {};
let selected = '';
let dirty = false;
let busy = false;
let reachable = false;
let generation = 0;

function render() {
  const device = devices[selected];
  const online = reachable && Boolean(device);
  el('device').disabled = busy || !reachable || !selected;
  el('save').disabled = el('reset').disabled = busy || !online;
  for (const id of ['battery', 'usb', 'mode']) el(id).disabled = busy || !selected;

  let message = 'Connected';
  if (!reachable) message = 'Cannot reach the gateway. Reconnecting…';
  else if (!selected) message = 'No compatible controller connected. Waiting for a controller…';
  else if (!device) message = 'Controller disconnected. Waiting for it to reconnect…';
  if (el('connection').textContent !== message) el('connection').textContent = message;
  if (!online || busy || dirty) return;
  el('battery').value = device.battery_seconds;
  el('usb').value = device.usb_seconds;
  el('mode').value = device.power_mode;
  el('defaults').textContent = 'Defaults: battery ' + device.battery_default +
    's, USB ' + device.usb_default + 's.';
}

function updateDevices(snapshot) {
  devices = snapshot;
  reachable = true;
  const ids = Object.keys(devices);
  // Never switch the target when another device is the only one online.
  if (!selected) selected = ids[0] || '';
  if (selected && !devices[selected]) ids.unshift(selected);
  const selector = el('device');
  const names = ids.map(id => devices[id] ? id : id + ' (offline)');
  if (names.length !== selector.length ||
      names.some((name, i) => selector.options[i].text !== name)) {
    selector.replaceChildren(...ids.map((id, i) => new Option(names[i], id)));
    selector.value = selected;
  }
  render();
}

async function refresh() {
  const started = generation;
  try {
    if (busy || document.hidden) return;
    const response = await fetch(base + '/api', {signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw Error();
    const snapshot = await response.json();
    if (started === generation) updateDevices(snapshot);
  } catch {
    if (started === generation) {
      reachable = false;
      render();
    }
  } finally {
    setTimeout(refresh, 5000);
  }
}

function canDiscard() {
  return !dirty || window.confirm('Discard unsaved changes for ' + selected + '?');
}

function showOutcome(message) {
  el('status').textContent = message;
}

async function save(reset) {
  if (busy || !reachable || !devices[selected] || (reset && !canDiscard())) return;
  const target = selected;
  const values = {
    battery_seconds: reset ? -1 : Number(el('battery').value),
    usb_seconds: reset ? -1 : Number(el('usb').value),
    power_mode: reset ? 0 : Number(el('mode').value)
  };
  const retry = reset ? 'Reset defaults' : 'Save';
  const uncertain = 'Save unconfirmed for ' + target +
    '. Verify the device before choosing ' + retry + ' again.';
  generation++;
  busy = true;
  render();
  showOutcome('Saving on ' + target + '…');
  try {
    const response = await fetch(base + '/api/' + encodeURIComponent(target), {
      method: 'PUT', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(values), signal: AbortSignal.timeout(15000)
    });
    const data = await response.json();
    if (!response.ok) {
      if ([400, 403, 409, 502].includes(response.status) && data.error) {
        showOutcome('Save failed for ' + target + '. ' + data.error + '. Try ' + retry + ' again.');
      } else {
        showOutcome(uncertain);
      }
      return;
    }
    if (data.device_id !== target || data.saved !== true) {
      showOutcome(uncertain);
      return;
    }
    devices[target] = data;
    dirty = false;
    showOutcome('Saved on device ' + target + '.');
  } catch {
    // The write may have reached the device. Never retry automatically.
    showOutcome(uncertain);
  } finally {
    busy = false;
    render();
  }
}

el('device').onchange = () => {
  if (busy || !canDiscard()) {
    el('device').value = selected;
    return;
  }
  selected = el('device').value;
  dirty = false;
  showOutcome('');
  render();
};
el('form').oninput = () => {
  dirty = true;
  showOutcome('Unsaved changes');
};
window.addEventListener('beforeunload', event => {
  if (!dirty && !busy) return;
  event.preventDefault();
  event.returnValue = true;
});
el('form').onsubmit = event => { event.preventDefault(); save(false); };
el('reset').onclick = () => save(true);
refresh();
</script></html>'''

class DeviceSettings:
    def __init__(self, origin):
        self.origin = origin
        self.devices = {}
        self.pending = {}

    async def receive(self, ws, data):
        if not isinstance(data, dict) or not re.fullmatch(r'[0-9a-f]{12}', str(data.get('device_id', ''))):
            raise ValueError('Invalid device identity')
        for key in ('battery_seconds', 'usb_seconds', 'battery_default', 'usb_default'):
            if type(data.get(key)) is not int or not 0 <= data[key] <= 86400:
                raise ValueError('Invalid timeout')
        if type(data.get('power_mode')) is not int or data['power_mode'] not in (0, 1, 2):
            raise ValueError('Invalid power mode')
        device = data['device_id']
        # A socket cannot claim another controller after registration.
        if any(sock is ws and identity != device for identity, (sock, _) in self.devices.items()):
            raise ValueError('Device identity changed')
        self.devices[device] = (ws, data)
        request_id = data.get('request_id')
        item = self.pending.get(request_id)
        if item and item[0] == device and item[1] is ws and not item[2].done():
            item[2].set_result(data)

    def disconnect(self, ws):
        for device, (sock, _) in list(self.devices.items()):
            if sock is ws:
                del self.devices[device]
        for _, sock, future in self.pending.values():
            if sock is ws and not future.done():
                future.set_exception(ConnectionError('Controller disconnected; reconnect and verify settings'))

    async def page(self, request):
        return web.Response(text=PAGE, content_type='text/html', headers={'Cache-Control':'no-store'})

    async def get(self, request):
        return web.json_response({key: state for key, (ws, state) in self.devices.items() if not ws.closed}, headers={'Cache-Control':'no-store'})

    async def put(self, request):
        origin = request.headers.get('Origin', '')
        parsed = urlsplit(origin)
        same_host = parsed.scheme in ('http', 'https') and parsed.netloc == request.host and not parsed.path and not parsed.query and not parsed.fragment
        if not origin or not (same_host or (self.origin and origin == self.origin)):
            raise web.HTTPForbidden(text='Invalid controller origin')
        try:
            data = await request.json()
            if not isinstance(data, dict) or set(data) != {'battery_seconds','usb_seconds','power_mode'}:
                raise ValueError('Invalid settings')
            bat, usb, mode = (data[k] for k in ('battery_seconds','usb_seconds','power_mode'))
            if any(type(x) is not int for x in (bat, usb, mode)) or mode not in (0,1,2):
                raise ValueError('Invalid power mode or timeout')
            if not ((bat == usb == -1) or (0 <= bat <= 86400 and 0 <= usb <= 86400)):
                raise ValueError('Timeout must be 0–86400 seconds')
            device = request.match_info['device']
            entry = self.devices.get(device)
            if not entry or entry[0].closed:
                return web.json_response({'error':'Controller offline'}, status=409)
            if any(item[0] == device for item in self.pending.values()):
                return web.json_response({'error':'Another save is pending'}, status=409)
            ws = entry[0]
            request_id = uuid.uuid4().hex
            future = asyncio.get_running_loop().create_future()
            self.pending[request_id] = (device, ws, future)
            try:
                await ws.send_json({'event':'controller/settings/set', 'data':{**data,'request_id':request_id}})
                result = await asyncio.wait_for(future, timeout=12)
                if result.get('saved') is not True:
                    return web.json_response({'error':'Device could not save settings'}, status=502)
                return web.json_response(result)
            except (asyncio.TimeoutError, ConnectionError):
                return web.json_response({'error':'Save unconfirmed; reconnect and verify settings'}, status=504)
            finally:
                self.pending.pop(request_id, None)
        except (ValueError, TypeError, json.JSONDecodeError):
            return web.json_response({'error':'Invalid settings'}, status=400)

    def routes(self, app):
        app.router.add_get('/settings', self.page)
        app.router.add_get('/settings/', self.page)
        app.router.add_get('/settings/api', self.get)
        app.router.add_put('/settings/api/{device}', self.put)
