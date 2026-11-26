"""Тест 9: полный сценарий "как в терминале" на TkAgg: фигура dpi=500
(oversize), interactive(), затем настоящий plt.show(block=True) из скрипта.
Окно должно быть вписано в экран, Esc — закрывать его с сохранением,
а ПОСЛЕ закрытия show должен вернуть фигуре исходные dpi и размер,
чтобы savefig() в этом же запуске пошёл в исходном размере.
"""
import os, sys, json
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM'):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import pycasso

if os.path.exists('t9.json'):
    os.remove('t9.json')
fig = pycasso.figure('t9', figsize=(10, 5), dpi=500)   # 5000x2500 px
ax = fig.add_subplot(111)
ax.plot([0, 1], [0, 1])
t1 = pycasso.text(0.1, 0.8, 'подпись 1')
ann = pycasso.annotate('аннотация', xy=(0.5, 0.5), xytext=(0.5, 0.6))

ORIG = ((round(float(fig.get_size_inches()[0]), 4),
         round(float(fig.get_size_inches()[1]), 4)), float(fig.get_dpi()))

SAVE_CALLS = []
_orig_save = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _orig_save())[1]

pycasso.interactive()   # pin: dpi уменьшен до вписывания, окно зафиксировано

D_pinned = float(fig.get_dpi())
assert D_pinned < 499, f'oversize-фигура не вписана в экран (dpi={D_pinned})'
from matplotlib import _pylab_helpers
mng = fig.canvas.manager
assert mng is not None

# Планируем "нажатие Esc" сразу после входа в mainloop plt.show():
# Toplevel bind сработает независимо от фокуса внутри окна.
win = mng.window
def _press_escape():
    try:
        win.focus_force()
        win.update_idletasks()
        win.event_generate('<Escape>')
    except Exception:
        pass  # окно могло быть уже закрыто
win.after(800, _press_escape)

plt.show(block=True)   # настоящий show из скрипта пользователя

# 1) Esc закрыл окно, сохранение ровно одно
assert SAVE_CALLS == [1], f'сохранений {len(SAVE_CALLS)}, ожидался 1'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Esc'

# 2) dpi и размер восстановлены после show -> savefig пойдёт правильно
cur = (round(float(fig.get_size_inches()[0]), 4),
       round(float(fig.get_size_inches()[1]), 4))
assert float(fig.get_dpi()) == 500.0, f'dpi не восстановлен: {fig.get_dpi()}'
assert cur == ORIG[0], f'figsize не восстановлен: {cur} != {ORIG[0]}'

# 3) json записан, обе подписи на месте
data = json.load(open('t9.json', encoding='utf-8'))
assert 'подпись 1' in data and 'аннотация' in data, f'ключи: {sorted(data)}'

# 4) обёртка снята — plt.show снова настоящий
assert not getattr(plt.show, '_pycasso_restores', False), 'plt.show не развернут'

print(f'ok: dpi {500} -> {D_pinned:.0f} -> 500 (восстановлен), окно закрыто по Esc')
print('TEST9 OK: терминальный TkAgg-сценарий с plt.show() работает целиком')
