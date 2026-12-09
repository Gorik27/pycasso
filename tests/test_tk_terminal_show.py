"""Тест 9: полный сценарий "как в терминале" на TkAgg: фигура dpi=500
(oversize), interactive(), затем настоящий plt.show(block=True) из скрипта.
Окно должно быть вписано в экран, семантика закрытия — тикет 04
keyboard-history: Esc — отмена (json не пишется, артисты откатаны),
Enter — сохранение. ПОСЛЕ закрытия show возвращает фигуре исходные dpi
и размер, чтобы savefig() в этом же запуске пошёл в исходном размере.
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

from matplotlib import _pylab_helpers


def schedule(win, key):
    """Планирует нажатие сразу после входа в mainloop plt.show():
    Toplevel bind срабатывает независимо от фокуса внутри окна."""
    def _press():
        try:
            win.focus_force()
            win.update_idletasks()
            win.event_generate(key)
        except Exception:
            pass  # окно могло быть уже закрыто
    win.after(800, _press)


# ===== Раунд 1: Esc — отмена (json не пишется, артисты откатаны) =====
p_ann0 = tuple(ann.get_position())
pycasso.interactive()   # pin: dpi уменьшен до вписывания, окно зафиксировано

D_pinned = float(fig.get_dpi())
assert D_pinned < 499, f'oversize-фигура не вписана в экран (dpi={D_pinned})'
mng = fig.canvas.manager
assert mng is not None
ann.set_position((0.7, 0.7))   # правка после входа в редактор: Esc должен откатить
schedule(mng.window, '<Escape>')
plt.show(block=True)   # настоящий show из скрипта пользователя

# 1) Esc закрыл окно БЕЗ сохранения
assert SAVE_CALLS == [], f'Esc записал json: сохранений {len(SAVE_CALLS)}'
assert not os.path.exists('t9.json'), 'Esc создал json'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Esc'

# 2) артисты откатаны к состоянию на входе в редактор
assert tuple(ann.get_position()) == p_ann0, \
    f'Esc не откатил аннотацию: {ann.get_position()} != {p_ann0}'

# 3) dpi и размер восстановлены после show -> savefig пойдёт правильно
cur = (round(float(fig.get_size_inches()[0]), 4),
       round(float(fig.get_size_inches()[1]), 4))
assert float(fig.get_dpi()) == 500.0, f'dpi не восстановлен: {fig.get_dpi()}'
assert cur == ORIG[0], f'figsize не восстановлен: {cur} != {ORIG[0]}'
print('ok 1: Esc — отмена без json, артисты на месте, геометрия возвращена')

# ===== Раунд 2: Enter — сохранение ==========================================
# Окно закрыто -> pyplot забыл фигуру; возвращаем ей менеджер текущего
# (TkAgg) backend'а тем же механизмом, что и сама библиотека.
pycasso._reattach_figs([fig])
assert fig.canvas.manager is not None
SAVE_CALLS.clear()
pycasso.interactive()
assert fig.canvas.manager is not None
schedule(fig.canvas.manager.window, '<Return>')
plt.show(block=True)

assert SAVE_CALLS == [1], f'сохранений {len(SAVE_CALLS)}, ожидался 1'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Enter'

# dpi/размер снова восстановлены (_install_show_restore работает и тут)
cur = (round(float(fig.get_size_inches()[0]), 4),
       round(float(fig.get_size_inches()[1]), 4))
assert float(fig.get_dpi()) == 500.0, f'dpi не восстановлен: {fig.get_dpi()}'
assert cur == ORIG[0], f'figsize не восстановлен: {cur} != {ORIG[0]}'

# json записан, обе подписи на месте
data = json.load(open('t9.json', encoding='utf-8'))['texts']
assert 'подпись 1' in data and 'аннотация' in data, f'ключи: {sorted(data)}'

# обёртка снята — plt.show снова настоящий
assert not getattr(plt.show, '_pycasso_restores', False), 'plt.show не развернут'

print(f'ok 2: Enter — json записан, dpi 500 -> {float(fig.get_dpi())} (восстановлен)')
print('TEST9 OK: терминальный TkAgg-сценарий с plt.show(): Esc отмена, Enter сохранение')
