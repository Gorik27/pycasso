"""Тест 25 (тикет inset-axes 02): subprocess-сценарий для врезок.

Дочерний процесс (реально запускаемый интерпретатором, MPLBACKEND=TkAgg —
как в _run_editor_subprocess, образец — tests/test_subprocess_esc_enter.py)
открывает pyplot-редактор, САМ перетаскивает врезку синтетическими
canvas-событиями и закрывает окно:
- Enter — json записан; родитель через _reload_and_apply_positions()
  применяет сохранённый offset к СВОЕЙ живой врезке;
- Esc — json не пишется; прямоугольник родителя не меняется.

Нужен Tk (реальное окно редактора в дочернем процессе).
"""
import os
import sys
import json
import subprocess
import tempfile
import shutil

for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM',
          '_PYCASSO_INTERACTIVE', '_PLTA_INTERACTIVE', 'MPLBACKEND'):
    os.environ.pop(k, None)
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

ENV = tempfile.mkdtemp(prefix='pycasso_subinset_')
CHILD = os.path.join(ENV, 'child_inset.py')
with open(CHILD, 'w', encoding='utf-8') as f:
    f.write(f'''# -*- coding: utf-8 -*-
# дочерний "редактор": pyplot-окно TkAgg, сам тянет врезку и жмёт клавишу.
import os, sys
sys.path.insert(0, r"{BASE}")
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
import pycasso

name = os.environ['SUB_NAME']
fig = pycasso.figure(name, figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)
pycasso.text(0.5, 0.5, 'подпись')
axins = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax, name='zoom')
pycasso.interactive()

mng = fig.canvas.manager
assert mng is not None, 'окно редактора не создано'
win = mng.window
mode = os.environ.get('SUB_CLOSE_MODE', 'enter')


def do_drag():
    fig.canvas.draw()
    b = axins._pycasso_bounds
    x, y = ax.transAxes.transform((b[0] + b[2] * 0.8, b[1] + b[3] * 0.8))
    ev = lambda n, xx, yy: MouseEvent(n, fig.canvas, xx, yy, button=1)
    fig.canvas.callbacks.process('button_press_event',
                                 ev('button_press_event', x, y))
    fig.canvas.callbacks.process('motion_notify_event',
                                 ev('motion_notify_event', x + 20, y + 12))
    fig.canvas.callbacks.process('button_release_event',
                                 ev('button_release_event', x + 20, y + 12))


def press():
    try:
        win.deiconify()
        win.focus_force()
        win.update_idletasks()
        win.event_generate('<Return>' if mode == 'enter' else '<Escape>')
    except Exception:
        pass  # окно могло быть уже закрыто


win.after(600, do_drag)
win.after(1300, press)
plt.show(block=True)
''')

base_env = {k: v for k, v in os.environ.items()
            if k not in ('_PYCASSO_INTERACTIVE', '_PLTA_INTERACTIVE')}
base_env['PYTHONIOENCODING'] = 'utf-8'
base_env['SUB_NAME'] = 'subins'


def run_child(mode):
    env = dict(base_env)
    env['SUB_CLOSE_MODE'] = mode
    r = subprocess.run([sys.executable, CHILD], env=env, cwd=ENV,
                       capture_output=True, text=True, timeout=240,
                       encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr)
        raise SystemExit(f'дочерний процесс ({mode}) упал: {r.returncode}')
    return r


orig_cwd = os.getcwd()
os.chdir(ENV)   # как у реального родителя: cwd, где лежит <name>.json
json_path = os.path.join(ENV, 'subins.json')
if os.path.exists(json_path):
    os.remove(json_path)

# Родитель строит фигуру с врезкой ДО редактора (как в реальном скрипте).
pycasso.init('subins')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)
axins = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax, name='zoom')
base_bounds = tuple(axins._pycasso_bounds)

# --- 1) Esc в ребёнке: json не создан, родитель не меняет прямоугольник ---
run_child('esc')
assert not os.path.exists(json_path), \
    'Esc в subprocess создал json — отмена не сработала'
pycasso._reload_and_apply_positions()
assert tuple(axins._pycasso_bounds) == base_bounds, \
    f'Esc в subprocess сдвинул врезку родителя: {axins._pycasso_bounds}'
print('ok 1: Esc в дочернем редакторе — json нет, врезка родителя не сдвинута')

# --- 2) Enter в ребёнке: json записан, родитель применяет offset -----------
run_child('enter')
assert os.path.exists(json_path), 'Enter в subprocess не записал json'
raw = json.load(open(json_path, encoding='utf-8'))
ins = raw['insets']['zoom']
off = ins['offset']
assert abs(off[0]) > 1e-6 and abs(off[1]) > 1e-6, \
    f'дочерний drag не попал в offset: {off}'
assert 'size_scale' not in ins, ins
print('ok 2: Enter в дочернем редакторе — offset =', off)

pycasso._reload_and_apply_positions()
expected = (0.55 + off[0], 0.55 + off[1], 0.30, 0.30)
got = tuple(axins._pycasso_bounds)
assert all(abs(a - b) <= 1e-9 for a, b in zip(got, expected)), \
    f'родитель не применил offset ребёнка: {got} != {expected}'
print('ok 3: _reload_and_apply_positions применил offset к живой врезке')

os.chdir(orig_cwd)   # на Windows каталог-cwd удалить нельзя
shutil.rmtree(ENV, ignore_errors=True)
print('TEST25 OK: subprocess-редактор — Esc не сдвигает врезку родителя, '
      'Enter применяет сохранённый offset')
