"""Тест 24 (тикеты inset-axes 02, 03): перенос и ресайз врезки в
pyplot-ветке на интерактивном backend'е (TkAgg). Синтетика mpl-событий
по canvas живого окна, клавиша — реальным event_generate по Toplevel.

Раунд A: Enter — сохранение: offset и size_scale врезки в json.
Раунд B: Esc — отмена: прямоугольник врезки (позиция и размер) возвращён,
json нет.
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
import pycasso

SAVE_CALLS = []
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]


def rect_px(axins):
    parent = axins._pycasso_parent
    b = axins._pycasso_bounds
    x0, y0 = parent.transAxes.transform((b[0], b[1]))
    x1, y1 = parent.transAxes.transform((b[0] + b[2], b[1] + b[3]))
    return (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))


def drag_inset(fig, axins, dx=20, dy=12):
    """Перенос и ресайз врезки синтетическими canvas-событиями."""
    fig.canvas.draw()
    ax = axins._pycasso_parent
    b = axins._pycasso_bounds
    x, y = ax.transAxes.transform((b[0] + b[2] * 0.8, b[1] + b[3] * 0.8))
    ev = lambda n, xx, yy: MouseEvent(n, fig.canvas, xx, yy, button=1)
    fig.canvas.callbacks.process('button_press_event',
                                 ev('button_press_event', x, y))
    fig.canvas.callbacks.process('motion_notify_event',
                                 ev('motion_notify_event', x + dx, y + dy))
    fig.canvas.callbacks.process('button_release_event',
                                 ev('button_release_event', x + dx, y + dy))
    # врезка выделена — ресайз за правый-верхний по display маркер
    fig.canvas.draw()
    r = rect_px(axins)
    hx, hy = r[0] + r[2] + 6.0, r[1] + r[3] + 6.0   # _SEL_PAD
    fig.canvas.callbacks.process('button_press_event',
                                 ev('button_press_event', hx, hy))
    fig.canvas.callbacks.process('motion_notify_event',
                                 ev('motion_notify_event', hx + 25, hy + 15))
    fig.canvas.callbacks.process('button_release_event',
                                 ev('button_release_event', hx + 25, hy + 15))


def round_editor(name, key, do_drag):
    if os.path.exists(name + '.json'):
        os.remove(name + '.json')
    SAVE_CALLS.clear()
    fig = pycasso.figure(name, figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 4)
    pycasso.text(0.5, 0.5, 'подпись')
    axins = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax, name='zoom')
    b0 = tuple(axins._pycasso_bounds)
    pycasso.interactive()          # backend уже интерактивный -> ветка pin
    mng = fig.canvas.manager
    assert mng is not None, 'менеджер окна не создан'
    win = mng.window
    win.deiconify()
    win.update_idletasks()
    win.focus_force()
    win.update()
    if do_drag:
        drag_inset(fig, axins)
        assert tuple(axins._pycasso_bounds) != b0, 'перенос не применился'
    try:
        win.event_generate(key)
        win.update()
    except Exception as e:
        # окно уничтожено внутри обработчика клавиши — ожидаемо
        print(f'(update после закрытия: {type(e).__name__} — ожидаемо)')
    return fig, axins, b0


# --- Раунд A: Enter — сохранение -----------------------------------------
fig, axins, b0 = round_editor('t24a', '<Return>', do_drag=True)
assert SAVE_CALLS == [1], f'Enter: сохранений {len(SAVE_CALLS)}, ожидался 1'
data = json.load(open('t24a.json', encoding='utf-8'))
assert 'zoom' in data['insets'], sorted(data['insets'])
raw = data['insets']['zoom']
off = raw['offset']
assert abs(off[0]) > 1e-6 and abs(off[1]) > 1e-6, \
    f'drag не попал в offset: {off}'
sc = raw.get('size_scale')
assert sc is not None and abs(sc[0] - 1) > 1e-3 \
    and abs(sc[1] - 1) > 1e-3, f'ресайз не попал в size_scale: {sc}'
assert not [p for p in fig.artists if getattr(p, '_pycasso_frame', False)], \
    'рамки остались в fig.artists после закрытия'
print('ok A: Enter — offset врезки =', off)
plt.close(fig)

# --- Раунд B: Esc — отмена ------------------------------------------------
fig, axins, b0 = round_editor('t24b', '<Escape>', do_drag=True)
assert SAVE_CALLS == [], f'Esc записал json: сохранений {len(SAVE_CALLS)}'
assert not os.path.exists('t24b.json'), 'Esc создал json'
assert tuple(axins._pycasso_bounds) == b0, \
    f'Esc не вернул прямоугольник: {axins._pycasso_bounds} != {b0}'
assert not [p for p in fig.artists if getattr(p, '_pycasso_frame', False)], \
    'рамки остались в fig.artists после закрытия'
print('ok B: Esc — прямоугольник восстановлен, json нет')
plt.close(fig)

print('TEST24 OK: pyplot-окно (TkAgg) — врезку можно тянуть и '
      'масштабировать маркерами, Enter сохраняет offset/size_scale, '
      'Esc откатывает')
