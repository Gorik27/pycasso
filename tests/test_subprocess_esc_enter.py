"""Тест 20 (тикет 04 keyboard-history): subprocess-редактор.

Дочерний процесс (реально запускаемый интерпретатором, MPLBACKEND=TkAgg,
_PYCASSO_INTERACTIVE=1 — как это делает _run_editor_subprocess) открывает
pyplot-редактор и закрывает его по нажатию:
- Esc — отмена: json НЕ пишется; родитель (проверяется по содержимому
  файла до/после) не имеет новых позиций — состояние родителя не меняется;
- Enter — сохранение: json записан, родитель его подхватывает через
  _reload_and_apply_positions.

Нужен Tk (реальное окно редактора в дочернем процессе).
"""
import os, sys, json, subprocess, tempfile, shutil, textwrap
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM',
          '_PYCASSO_INTERACTIVE', '_PLTA_INTERACTIVE', 'MPLBACKEND'):
    os.environ.pop(k, None)
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: F401
import pycasso

ENV = tempfile.mkdtemp(prefix='pycasso_subesc_')
CHILD = os.path.join(ENV, 'child_editor.py')
with open(CHILD, 'w', encoding='utf-8') as f:
    f.write(f'''# -*- coding: utf-8 -*-
# дочерний "редактор": тот же код, что выполняет _run_editor_subprocess,
# перезапуская скрипт пользователя в отдельном процессе.
import os, sys
sys.path.insert(0, r"{BASE}")
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import pycasso

name = os.environ['SUB_NAME']
fig = pycasso.figure(name, figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.plot([0, 1], [0, 1])
ann = pycasso.annotate('точка P', xy=(0.5, 0.5), xytext=(0.5, 0.5))

pycasso.interactive()

mode = os.environ.get('SUB_CLOSE_MODE', 'esc')
mng = fig.canvas.manager
assert mng is not None, 'окно редактора не создано'
win = mng.window


def press():
    try:
        win.deiconify()
        win.focus_force()
        win.update_idletasks()
        win.event_generate('<Escape>' if mode == 'esc' else '<Return>')
    except Exception:
        pass  # окно могло быть уже закрыто


win.after(600, press)
plt.show(block=True)
''')

base_env = {k: v for k, v in os.environ.items()
            if k not in ('_PYCASSO_INTERACTIVE', '_PLTA_INTERACTIVE')}
base_env['PYTHONIOENCODING'] = 'utf-8'
base_env['SUB_NAME'] = 'sub'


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


# --- 1) Esc в ребёнке: json не создан, родителю нечего применять ----------
json_path = os.path.join(ENV, 'sub.json')
run_child('esc')
assert not os.path.exists(json_path), \
    'Esc в subprocess создал json — отмена не сработала'
print('ok 1: Esc в дочернем редакторе — json не записан')

# Родитель после отмены: _reload_and_apply_positions не находит файла и
# не меняет состояние (позиция аннотации остаётся координатой вызова).
os.chdir(ENV)   # как у реального родителя: cwd, где лежит <name>.json
pycasso.init('sub')
fig = plt.figure(figsize=(6, 4), dpi=100)
ann = pycasso.annotate('точка P', xy=(1.0, 1.0), xytext=(1.0, 1.0))
pycasso._reload_and_apply_positions()
assert tuple(ann.get_position()) == (1.0, 1.0), \
    f'родитель применил позиции после отмены: {ann.get_position()}'
print('ok 2: родитель после Esc не применил никаких новых позиций')

# --- 2) Enter в ребёнке: json записан, родитель применяет ------------------
run_child('enter')
assert os.path.exists(json_path), 'Enter в subprocess не записал json'
data = json.load(open(json_path, encoding='utf-8'))['texts']
assert 'точка P' in data, f'ключи: {sorted(data)}'
print('ok 3: Enter в дочернем редакторе — json =', data['точка P'])

pycasso.init('sub')
fig2 = plt.figure(figsize=(6, 4), dpi=100)
ann2 = pycasso.annotate('точка P', xy=(1.0, 1.0), xytext=(1.0, 1.0))
pycasso._reload_and_apply_positions()
entry = pycasso._state['saved']['точка P']
assert 'offset' in entry, f'новый формат json: {entry}'
assert abs(entry['offset'][0]) < 1e-9 and abs(entry['offset'][1]) < 1e-9, \
    f'смещение не нулевое (drag не был заменой координат): {entry}'
print('ok 4: родитель после Enter применил сохранённые смещения')

# --- 3) Сам _run_editor_subprocess: сравнение json до/после в родителе -----
# Ребёнок эмулируется в этом же процессе (как в test_backend_detection,
# Тест 5): exec дочернего скрипта вместо реального Popen.
os.chdir(ENV)
pycasso.init('par')
figp = plt.figure(figsize=(6, 4), dpi=100)
annp = pycasso.annotate('точка P', xy=(1.0, 1.0), xytext=(1.0, 1.0))

child2 = os.path.join(ENV, 'child2.py')
with open(child2, 'w', encoding='utf-8') as f:
    f.write(textwrap.dedent('''
        # дочерний "редактор": Enter пишет offsets в json, Esc — нет.
        import os, json
        mode = os.environ['SUB_CLOSE_MODE']
        if mode == 'enter':
            json.dump({'точка P': {'offset': [0.25, 0.25]}},
                      open('par.json', 'w', encoding='utf-8'),
                      ensure_ascii=False)
    '''))


class FakeProc:
    def __init__(self): self.returncode = 0
    def wait(self): return 0


def fake_popen(args, env=None, **kw):
    env['SUB_NAME'] = 'par'
    exec(compile(open(child2, encoding='utf-8').read(), child2, 'exec'),
         {'__name__': '__main__', '__file__': child2})
    return FakeProc()


ORIG_FIND = pycasso._find_script
ORIG_POPEN = pycasso._get_unhooked_popen
pycasso._find_script = lambda: child2
pycasso._get_unhooked_popen = lambda: fake_popen
try:
    os.environ['SUB_CLOSE_MODE'] = 'esc'   # exec-ребёнок читает os.environ
    pycasso._run_editor_subprocess('TkAgg')   # Esc: json не менялся
    assert tuple(annp.get_position()) == (1.0, 1.0), \
        f'родитель применил позиции после отмены ребёнка: {annp.get_position()}'

    os.environ['SUB_CLOSE_MODE'] = 'enter'
    pycasso._run_editor_subprocess('TkAgg')   # Enter: json изменился
    entry = pycasso._state['saved'].get('точка P')
    assert entry and abs(entry['offset'][0] - 0.25) < 1e-9, \
        f'родитель не применил новые позиции ребёнка: {entry}'
    assert abs(annp.get_position()[0] - 1.25) < 1e-9, \
        f'позиция аннотации не обновлена: {annp.get_position()}'
finally:
    pycasso._find_script = ORIG_FIND
    pycasso._get_unhooked_popen = ORIG_POPEN
print('ok 5: _run_editor_subprocess — Esc не применяет, Enter применяет')

shutil.rmtree(ENV, ignore_errors=True)
print('TEST20 OK: subprocess-редактор — Esc не даёт родителю новых позиций, '
      'Enter применяет')
