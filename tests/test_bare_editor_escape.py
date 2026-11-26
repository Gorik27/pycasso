"""Тест 5: выход из собственного окна редактора по клавише Esc (тест 1).

Раунд A: Esc генерируется на САМОМ КАНВАСЕ (tkcanvas) — реалистичный
случай, когда фокус на графике после клика мышью.
Раунд B: Esc генерируется на корневом окне — bind_all обязан поймать
клавишу независимо от того, на каком виджете фокус.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import tkinter as tk
import pycasso

ORIG_MAINLOOP = tk.Tk.mainloop
SAVE_CALLS = []


def patched_mainloop(self, *a, **kw):
    """Перед входом в mainloop планируем нажатие Esc (как по клавиатуре)."""
    target = ESC_TARGET[0]
    if target == 'canvas':
        def press():
            widget = fig_refs[0].canvas.get_tk_widget()
            widget.focus_force()
            widget.event_generate('<Escape>')
    else:  # 'root'
        def press():
            self.focus_force()
            self.event_generate('<Escape>')
    self.after(400, press)
    return ORIG_MAINLOOP(self, *a, **kw)


# считаем вызовы сохранения (оригинал запоминаем до патча)
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]

tk.Tk.mainloop = patched_mainloop

for rnd, target, name in [('A', 'canvas', 't5a'), ('B', 'root', 't5b')]:
    ESC_TARGET = [target]
    fig_refs = [None]
    SAVE_CALLS.clear()
    if os.path.exists(f'{name}.json'):
        os.remove(f'{name}.json')

    pycasso.init(name)
    fig, ax = plt.subplots(figsize=(8, 6), dpi=100)
    ax.plot([0, 1], [0, 1])
    ann = pycasso.annotate('точка A', xy=(0.5, 0.5), xytext=(0.5, 0.5))
    fig_refs[0] = fig

    ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
    pycasso.interactive()

    # 1) окно закрылось по Esc, сохранение вызвано РОВНО один раз
    assert SAVE_CALLS == [1], f'раунд {rnd}: сохранений {len(SAVE_CALLS)}, ожидался 1'
    # 2) геометрия не изменилась
    assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
        f'раунд {rnd}: геометрия изменилась'
    # 3) canvas вернулся на статичный backend
    assert fig.canvas.__class__.__module__.endswith('backend_agg'), \
        f'раунд {rnd}: canvas не восстановлен'
    # 4) json записан, позиция на месте (drag'а не было)
    data = json.load(open(f'{name}.json', encoding='utf-8'))
    assert 'точка A' in data, f'раунд {rnd}: нет ключа в json'
    print(f'раунд {rnd} ({target}): json =', data['точка A'])
    plt.close(fig)  # убрать фигуру из pyplot перед следующим раундом
    print(f'РАУНД {rnd} OK: Esc закрывает окно редактора и сохраняет json')

tk.Tk.mainloop = ORIG_MAINLOOP
print('TEST5 OK: Esc закрывает собственное окно редактора (canvas и root)')
