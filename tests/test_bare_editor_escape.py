"""Тест 5: закрытие собственного окна редактора — новая семантика
(тикет 02 keyboard-history: Esc/крестик — отмена, Enter — сохранение).

Раунд A: Esc на САМОМ КАНВАСЕ — отмена: json не пишется, состояние
артистов (позиция после синтетического drag'а) возвращается к исходному.
Раунд B: Esc на корневом окне — то же (bind_all ловит клавишу при любом
фокусе).
Раунд C: Enter на корневом окне — сохранение: json записан, изменённая
позиция в json.
Раунд D: «крестик» — вызов команды WM_DELETE_WINDOW — отмена, как Esc.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
import tkinter as tk
import pycasso

ORIG_MAINLOOP = tk.Tk.mainloop
SAVE_CALLS = []

KEY = None       # что нажать в этом раунде: 'Escape' | 'Return' | 'wm'
TARGET = None    # где генерировать: 'canvas' | 'root' (для wm не важно)
fig_refs = [None, None]  # [фигура, артист для синтетического drag'а]


def synth_drag(dx=0.03, dy=0.04):
    """Синтетический drag аннотации (canvas-события mpl, как в test_arrow_tip)."""
    fig = fig_refs[0]
    ann = fig_refs[1]
    canvas = fig.canvas
    pos = ann.get_position()
    x0, y0 = ann.get_transform().transform(pos)
    x1, y1 = ann.get_transform().transform((pos[0] + dx, pos[1] + dy))
    ev = lambda name, x, y: MouseEvent(name, canvas, x, y)
    canvas.callbacks.process('button_press_event', ev('button_press_event', x0, y0))
    canvas.callbacks.process('motion_notify_event', ev('motion_notify_event', x1, y1))
    canvas.callbacks.process('button_release_event', ev('button_release_event', x1, y1))


def patched_mainloop(self, *a, **kw):
    """До входа в mainloop: drag, затем клавиша/крестик."""
    self.after(400, synth_drag)

    def press():
        if KEY == 'wm':
            # «крестик»: вызываем зарегистрированную команду WM_DELETE_WINDOW
            cmd = self.tk.call('wm', 'protocol', self._w, 'WM_DELETE_WINDOW')
            self.tk.call(cmd)
        elif TARGET == 'canvas':
            widget = fig_refs[0].canvas.get_tk_widget()
            widget.focus_force()
            widget.event_generate(f'<{KEY}>')
        else:
            self.focus_force()
            self.event_generate(f'<{KEY}>')
    self.after(800, press)
    return ORIG_MAINLOOP(self, *a, **kw)


# считаем вызовы сохранения (оригинал запоминаем до патча)
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]

tk.Tk.mainloop = patched_mainloop

ROUNDS = [('A', 'Escape', 'canvas', 't5a', False),
          ('B', 'Escape', 'root', 't5b', False),
          ('C', 'Return', 'root', 't5c', True),
          ('D', 'wm', None, 't5d', False)]

for rnd, key, target, name, should_save in ROUNDS:
    KEY, TARGET = key, target
    SAVE_CALLS.clear()
    if os.path.exists(f'{name}.json'):
        os.remove(f'{name}.json')

    pycasso.init(name)
    fig, ax = plt.subplots(figsize=(8, 6), dpi=100)
    ax.plot([0, 1], [0, 1])
    ann = pycasso.annotate('точка A', xy=(0.5, 0.5), xytext=(0.5, 0.6))
    fig_refs[0] = fig
    fig_refs[1] = ann

    POS0 = ann.get_position()
    FS0 = ann.get_fontsize()
    XY0 = tuple(ann.xy)
    ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
    pycasso.interactive()

    # окно закрылось; количество сохранений
    if should_save:
        assert SAVE_CALLS == [1], f'раунд {rnd}: сохранений {len(SAVE_CALLS)}, ожидался 1'
        assert os.path.exists(f'{name}.json'), f'раунд {rnd}: json не записан'
        data = json.load(open(f'{name}.json', encoding='utf-8'))['texts']
        assert 'точка A' in data, f'раунд {rnd}: нет ключа в json'
        # drag был — смещение не нулевое
        off = data['точка A']['offset']
        assert abs(off[0]) > 1e-6 and abs(off[1]) > 1e-6, \
            f'раунд {rnd}: смещение из drag не попало в json: {off}'
        print(f'раунд {rnd} (Enter): json =', data['точка A'])
    else:
        assert SAVE_CALLS == [], f'раунд {rnd}: сохранений {len(SAVE_CALLS)}, ожидалось 0'
        assert not os.path.exists(f'{name}.json'), f'раунд {rnd}: json не должен появиться'
        # атомарность: позиция/размер/кончик возвращены к значениям ДО редактора
        assert tuple(ann.get_position()) == POS0, \
            f'раунд {rnd}: позиция не восстановлена: {ann.get_position()} vs {POS0}'
        assert ann.get_fontsize() == FS0, f'раунд {rnd}: fontsize не восстановлен'
        assert tuple(ann.xy) == XY0, f'раунд {rnd}: кончик не восстановлен'
        print(f'раунд {rnd} ({key}): отмена — json нет, состояние возвращено')
    # геометрия не изменилась
    assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
        f'раунд {rnd}: геометрия изменилась'
    # canvas вернулся на статичный backend
    assert fig.canvas.__class__.__module__.endswith('backend_agg'), \
        f'раунд {rnd}: canvas не восстановлен'
    plt.close(fig)  # убрать фигуру из pyplot перед следующим раундом

# повторные Esc/Enter безвредны: второй interactive() в том же процессе —
# закрытие не должно падать (флаг closed уже не активен, окно новое)
pycasso.init('t5rep')
fig, ax = plt.subplots(figsize=(6, 4), dpi=100)
pycasso.text(0.5, 0.5, 'повтор')
fig_refs[0] = fig
fig_refs[1] = None
# drag в повторной сессии не нужен: подменяем функцию, которую зовёт
# patched_mainloop до нажатия клавиши
globals()['synth_drag'] = lambda dx=0.0, dy=0.0: None
KEY, TARGET = 'Escape', 'root'
pycasso.interactive()
assert not os.path.exists('t5rep.json'), 'повторная сессия: json не должен появиться'
plt.close(fig)

tk.Tk.mainloop = ORIG_MAINLOOP
print('TEST5 OK: Esc/крестик — отмена с восстановлением, Enter — сохранение')
