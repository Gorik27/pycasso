"""Тест 23 (тикет inset-axes 02): перенос врезки в СОБСТВЕННОМ окне
редактора (bare-ветка, Tk). Синтетика mpl-событий внутри живого mainloop.

Раунд A: Enter — сохранение: json записан, offset врезки из drag'а не
нулевой, после закрытия рамок в fig.artists нет, canvas снова Agg.
Раунд B: Esc — отмена: json нет, прямоугольник врезки возвращён к
значению ДО редактора.
Раунд C: фигура ТОЛЬКО с врезкой (без подписей) открывает редактор —
Enter пишет json с этой врезкой (до тикета таких фигур редактор не
открывал).

Нужен Tk (реальное окно редактора).
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
import tkinter as tk
import pycasso

ORIG_MAINLOOP = tk.Tk.mainloop
MODE = {'key': None, 'drag': True}
STATE = {'fig': None, 'inset': None, 'bounds0': None, 'point': None}
SAVE_CALLS = []
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]


def synth_drag():
    """Перенос врезки синтетическими canvas-событиями изнутри окна."""
    if not MODE['drag']:
        return
    fig, axins = STATE['fig'], STATE['inset']
    canvas = fig.canvas
    canvas.draw()
    ax = axins._pycasso_parent
    x, y = STATE['point']
    ev = lambda name, xx, yy: MouseEvent(name, canvas, xx, yy, button=1)
    canvas.callbacks.process('button_press_event',
                             ev('button_press_event', x, y))
    canvas.callbacks.process('motion_notify_event',
                             ev('motion_notify_event', x + 18, y + 12))
    canvas.callbacks.process('button_release_event',
                             ev('button_release_event', x + 18, y + 12))


def patched_mainloop(self, *a, **kw):
    self.after(400, synth_drag)

    def press():
        if MODE['key'] is None:
            return
        self.focus_force()
        self.update_idletasks()
        self.event_generate(f'<{MODE["key"]}>')

    self.after(900, press)
    return ORIG_MAINLOOP(self, *a, **kw)


tk.Tk.mainloop = patched_mainloop

ROUNDS = [('A', 'Return', True, 't23a'),
          ('B', 'Escape', False, 't23b'),
          ('C', 'Return', True, 't23c')]

for rnd, key, should_save, name in ROUNDS:
    MODE.update(key=key, drag=(rnd != 'C'))
    SAVE_CALLS.clear()
    if os.path.exists(f'{name}.json'):
        os.remove(f'{name}.json')

    pycasso.init(name)
    fig = plt.figure(figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 4)
    if rnd != 'C':
        # Есть подпись и врезка — обычная сцена.
        pycasso.text(0.5, 0.5, 'подпись')
        axins = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax,
                                   name='zoom')
        fig.canvas.draw()
        b = axins._pycasso_bounds
        # Точка внутри врезки, но вне подписи (подпись в (0.5,0.5) осей —
        # это вне врезки, она левее/ниже).
        px, py = ax.transAxes.transform((b[0] + b[2] * 0.8,
                                         b[1] + b[3] * 0.8))
    else:
        # Фигура ТОЛЬКО с врезкой — никаких подписей.
        axins = pycasso.inset_axes([0.25, 0.25, 0.30, 0.30], ax=ax,
                                   name='only')
        fig.canvas.draw()
        px, py = 0, 0
    ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
    B0 = tuple(axins._pycasso_bounds) if rnd != 'C' else None
    STATE.update(fig=fig, inset=axins, bounds0=B0, point=(px, py))

    pycasso.interactive()   # статичный backend -> bare-редактор (Tk)

    if should_save:
        assert SAVE_CALLS == [1], \
            f'раунд {rnd}: сохранений {len(SAVE_CALLS)}, ожидалось 1'
        assert os.path.exists(f'{name}.json'), f'раунд {rnd}: json не записан'
        data = json.load(open(f'{name}.json', encoding='utf-8'))
        assert data['_pycasso_format'] == 2, data
        key_name = 'zoom' if rnd == 'A' else 'only'
        assert key_name in data['insets'], \
            f'раунд {rnd}: врезки нет в json: {sorted(data["insets"])}'
        if rnd == 'A':
            off = data['insets']['zoom']['offset']
            assert abs(off[0]) > 1e-6 and abs(off[1]) > 1e-6, \
                f'раунд {rnd}: drag не попал в offset: {off}'
            print(f'раунд {rnd} (Enter): offset =', off)
        else:
            print(f'раунд {rnd}: фигура только с врезкой — json записан')
        B1 = tuple(axins._pycasso_bounds)
        if rnd != 'C':
            assert B1 != B0, f'раунд {rnd}: перенос не применился'
        # рамки удалены при закрытии, в фигуре ничего временного не осталось
        assert not [p for p in fig.artists
                    if getattr(p, '_pycasso_frame', False)], \
            f'раунд {rnd}: рамки остались в fig.artists'
    else:
        assert SAVE_CALLS == [], \
            f'раунд {rnd}: сохранений {len(SAVE_CALLS)}, ожидалось 0'
        assert not os.path.exists(f'{name}.json'), \
            f'раунд {rnd}: json не должен появиться'
        assert tuple(axins._pycasso_bounds) == B0, \
            f'раунд {rnd}: прямоугольник не восстановлен: ' \
            f'{axins._pycasso_bounds} != {B0}'
        print(f'раунд {rnd} (Esc): отмена — json нет, прямоугольник возвращён')

    # геометрия фигуры не изменилась, canvas вернулся на Agg
    assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
        f'раунд {rnd}: геометрия изменилась'
    assert fig.canvas.__class__.__module__.endswith('backend_agg'), \
        f'раунд {rnd}: canvas не восстановлен'
    plt.close(fig)

tk.Tk.mainloop = ORIG_MAINLOOP
print('TEST23 OK: bare-редактор — врезку можно тянуть, Enter сохраняет, '
      'Esc откатывает, фигура только с врезкой открывается')
