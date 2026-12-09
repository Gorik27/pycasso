# -*- coding: utf-8 -*-
"""Тесты исправленной pycasso: детекция backend, перенос фигур, сохранение позиций."""
import os
import sys
import json
import shutil
import tempfile
import textwrap

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # корень проекта
ENV = tempfile.mkdtemp(prefix='pycasso_testenv_')  # временный cwd теста

# --- готовим окружение: пакет pycasso + фейковый GUI-бэкенд ---
shutil.rmtree(ENV, ignore_errors=True)
os.makedirs(os.path.join(ENV, 'pycasso'))
shutil.copy(os.path.join(BASE, 'pycasso', '__init__.py'),
            os.path.join(ENV, 'pycasso', '__init__.py'))

os.makedirs(os.path.join(ENV, 'fakegui'))
with open(os.path.join(ENV, 'fakegui', '__init__.py'), 'w') as f:
    f.write('')
with open(os.path.join(ENV, 'fakegui', 'backend.py'), 'w') as f:
    f.write(textwrap.dedent('''
        # Фейковый интерактивный backend: без дисплея.
        # plt.show(block=True) "показывает окно" и сразу эмулирует его
        # закрытие -> close_event -> сохранение json (как настоящий GUI).
        # Тикет 04: закрытие без метки = отмена; автозакрытие трактуем
        # как Enter (сохранение), как _PYCASSO_AUTOCLOSE_MS в живых окнах.
        from matplotlib import _pylab_helpers
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.backend_bases import FigureManagerBase, CloseEvent

        class FigureCanvas(FigureCanvasAgg):
            pass

        class FakeManager(FigureManagerBase):
            pass

        class Show:
            def __call__(self, *args, block=None):
                for mng in list(_pylab_helpers.Gcf.get_all_fig_managers()):
                    mng.canvas.figure._pycasso_close_save = True
                    CloseEvent('close_event', mng.canvas)._process()
                    _pylab_helpers.Gcf.destroy(mng)

        show = Show()
    '''))

sys.path.insert(0, ENV)
os.chdir(ENV)

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import _pylab_helpers
from matplotlib.backends.backend_agg import FigureCanvasAgg
import pycasso
from fakegui import backend as fake_backend

# Собственное Tk-окно не тестируем здесь (иначе на рабочих Tk/mpl тест
# зависнет в mainloop): этот тест про пути fakegui/fallback.
pycasso._run_bare_editor = lambda: False
ORIG_FIND_SCRIPT = pycasso._find_script  # оригинал до всех патчей
REAL_ENABLE = pycasso._enable_drag_and_save  # оригинал до всех патчей
fails = []

def check(cond, msg):
    print(('OK   ' if cond else 'FAIL ') + msg)
    if not cond:
        fails.append(msg)

def make_spy(fig_expected):
    """Шпион на _enable_drag_and_save: фиксирует, что в момент редактирования
    pyplot показывает ИМЕННО нашу фигуру и она на canvas нового backend."""
    def spy():
        cur = plt.gcf()
        check(cur is fig_expected,
              'в редакторе та же фигура с аннотациями (не новая пустая)')
        check(isinstance(cur.canvas, fake_backend.FigureCanvas),
              f'фигура на canvas нового backend ({type(cur.canvas).__module__}.{type(cur.canvas).__name__})')
        REAL_ENABLE()
    return spy

# ---------- Тест 1: детекция backend ----------
cases = {
    'agg': True, 'Agg': True, 'pdf': True,
    'TkAgg': False, 'QtAgg': False, 'qtagg': False, 'Qt5Agg': False,
    'WXAgg': False, 'MacOSX': False,
    'module://matplotlib_inline.backend_inline': True,
    'module://ipykernel.pylab.backend_inline': True,
    'module://ipympl.backend_nbagg': True,
}
orig_gb = matplotlib.get_backend
for name, expected in cases.items():
    matplotlib.get_backend = (lambda n: (lambda: n))(name)
    try:
        got = pycasso._is_static_backend()
        check(got == expected, f'_is_static_backend({name!r}) == {expected}')
    finally:
        matplotlib.get_backend = orig_gb

# ---------- Тест 2: полный цикл на Agg (in-process switch + перенос фигуры) ----------
if os.path.exists('plot1.json'):
    os.remove('plot1.json')

fig = plt.figure()
pycasso.init('plot1')
plt.gca().plot([1, 2, 3, 4], [1, 4, 9, 16], 'o-')
pycasso.annotate('Точка A', xy=(2, 4))
pycasso.annotate('Точка B', xy=(3, 9))

pycasso._pick_interactive_backend = lambda: 'module://fakegui.backend'
pycasso._enable_drag_and_save = make_spy(fig)
pycasso.interactive()

check(os.path.exists('plot1.json'), 'json сохранён после закрытия редактора (Agg)')
data = json.load(open('plot1.json', encoding='utf-8'))['texts']
check(set(data) == {'Точка A', 'Точка B'}, f'ключи в json корректны: {sorted(data)}')
check(matplotlib.get_backend() == 'Agg', f'backend возвращён к исходному ({matplotlib.get_backend()})')
check(_pylab_helpers.Gcf.get_fig_manager(fig.number) is not None,
      'фигура снова зарегистрирована в pyplot после возврата backend')
check(isinstance(fig.canvas, FigureCanvasAgg) and not isinstance(fig.canvas, fake_backend.FigureCanvas),
      f'canvas фигуры снова от исходного backend ({type(fig.canvas).__name__})')

# повторный прогон: позиции подхватываются из json
plt.close('all')
plt.figure()
pycasso.init('plot1')
ann2 = pycasso.annotate('Точка A', xy=(2, 4))
check(data['Точка A'] == {'offset': [0.0, 0.0]},
      f'в json записано нулевое смещение (dragа не было): {data["Точка A"]}')

# ---------- Тест 3: то же из РЕАЛЬНОГО inline-бэкенда (сценарий Spyder) ----------
plt.close('all')
plt.switch_backend('module://matplotlib_inline.backend_inline')
check(pycasso._is_static_backend() is True,
      f'inline определён как статичный (get_backend={matplotlib.get_backend()})')

if os.path.exists('plot2.json'):
    os.remove('plot2.json')
fig2 = plt.figure()
pycasso.init('plot2')
plt.gca().plot([1, 2, 3], [2, 3, 5], 'o-')
pycasso.annotate('Анн1', xy=(2, 3))
pycasso.annotate('Анн2', xy=(3, 5))

pycasso._pick_interactive_backend = lambda: 'module://fakegui.backend'
pycasso._enable_drag_and_save = make_spy(fig2)
pycasso.interactive()

check(os.path.exists('plot2.json'), 'json сохранён из inline-бэкенда (сценарий Spyder)')
check(matplotlib.get_backend() == 'module://matplotlib_inline.backend_inline',
      f'inline-бэкенд возвращён после редактора ({matplotlib.get_backend()})')
check(_pylab_helpers.Gcf.get_fig_manager(fig2.number) is not None,
      'фигура снова видна pyplot после inline-сценария (попадёт в Plots-pane)')

# ---------- Тест 4: произвольный module:// считается статичным ----------
matplotlib.get_backend = lambda: 'module://что-то.совсем.другое'
try:
    check(pycasso._is_static_backend() is True, 'произвольный module:// считается статичным')
finally:
    matplotlib.get_backend = orig_gb

# ---------- Тест 5: fallback на subprocess при ошибке switch ----------
plt.close('all')
plt.switch_backend('Agg')
if os.path.exists('plot3.json'):
    os.remove('plot3.json')

child = os.path.join(ENV, 'child_editor.py')
with open(child, 'w', encoding='utf-8') as f:
    f.write(textwrap.dedent('''
        # дочерний "редактор": эмулирует перезапуск скрипта в subprocess
        import os, sys, json
        name = os.environ['CHILD_NAME']
        json.dump({'Точка A': [9.0, 9.0]}, open(name + '.json', 'w'))
    '''))

class FakeProc:
    def __init__(self): self.returncode = 0
    def wait(self): return 0

captured = {}
def fake_popen(args, env=None, **kw):
    captured['args'] = args
    captured['env'] = env
    os.environ['CHILD_NAME'] = 'plot3'
    g = {'__name__': '__main__', '__file__': child}
    exec(compile(open(child, encoding='utf-8').read(), child, 'exec'), g)
    return FakeProc()

fig3 = plt.figure()
pycasso.init('plot3')
pycasso.annotate('Точка A', xy=(1, 1))

pycasso._enable_drag_and_save = pycasso._enable_drag_and_save.__wrapped__ if hasattr(pycasso._enable_drag_and_save, '__wrapped__') else pycasso._enable_drag_and_save
pycasso._get_unhooked_popen = lambda: fake_popen
pycasso._find_script = lambda: child
pycasso._pick_interactive_backend = lambda: 'QtAgg'
real_switch = plt.switch_backend
def failing_switch(b):
    raise ImportError('моделируем конфликт Qt-библиотек')
plt.switch_backend = failing_switch
pycasso.interactive()
plt.switch_backend = real_switch
pycasso._find_script = ORIG_FIND_SCRIPT

check(captured['args'][1] == child, 'fallback: запущен скрипт вызывающего')
check(os.path.exists('plot3.json'), 'fallback: json от дочернего процесса сохранён')
check(pycasso._state['annotations'][-1][0].get_position() == (9.0, 9.0),
      'fallback: позиции перезагружены в основной процесс')
check(captured['env'].get('_PYCASSO_INTERACTIVE') == '1' and
      captured['env'].get('MPLBACKEND') == 'QtAgg',
      'fallback: env для дочернего процесса корректен')
check(_pylab_helpers.Gcf.get_fig_manager(fig3.number) is not None,
      'fallback: фигура не потеряна после отката')

# ---------- Тест 6: _find_script через реальную цепочку вызовов ----------
plt.close('all')
plt.switch_backend('Agg')
found = {}
pycasso._get_unhooked_popen = lambda: (lambda args, env=None, **kw: (found.update(args=args), FakeProc())[1])
pycasso.init('plot1')
pycasso._state['annotations'] = [(type('A', (), {'get_position': lambda s: (0, 0), 'enable_dragging': lambda s: None,
                                              'disable_dragging': lambda s: None, 'get_text': lambda s: 'x',
                                              'figure': None})(), 'k')]
pycasso._pick_interactive_backend = lambda: 'QtAgg'
plt.switch_backend = failing_switch
this_file = os.path.abspath(__file__)
try:
    pycasso.interactive()
finally:
    plt.switch_backend = real_switch
check(found.get('args', [None, None])[1] == this_file,
      f'_find_script вернул скрипт вызывающего ({found.get("args", ["?", "?"])[1]})')

print()
if fails:
    print(f'ПРОВАЛЕНО тестов: {len(fails)}')
    for m in fails:
        print(' -', m)
    sys.exit(1)
print('ВСЕ ТЕСТЫ ПРОЙДЕНЫ')
