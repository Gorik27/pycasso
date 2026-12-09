"""Тест 6: семантика закрытия pyplot-окна на интерактивном backend'е
(TkAgg), тикет 04 keyboard-history: **Esc — отмена** (json не пишется,
артисты возвращаются к состоянию на входе в редактор), **крестик
(plt.close) — тоже отмена**, **Enter — сохранение**. Согласовано с
bare-редактором (тикет 02); механизмы клавиш — те же два, что раньше
только у Esc: bind на Toplevel + key_press_event на canvas.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import pycasso

SAVE_CALLS = []
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]


def round_editor(name, key):
    """Открывает pyplot-редактор, жмёт key ('Escape' | 'Return' | None)."""
    if os.path.exists(name + '.json'):
        os.remove(name + '.json')
    fig = pycasso.figure(name, figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)
    ax.plot([0, 1], [0, 1])
    ann = pycasso.annotate('точка B', xy=(0.4, 0.4), xytext=(0.4, 0.4))
    p0 = tuple(ann.get_position())
    pycasso.interactive()   # backend уже интерактивный -> ветка pin
    from matplotlib import _pylab_helpers
    mng = fig.canvas.manager
    assert mng is not None, 'менеджер окна не создан'

    # небольшая правка до закрытия: чтобы откат было что откатывать
    # (снимок на входе в редактор уже снят — именно к нему вернёт Esc)
    ann.set_position((0.6, 0.6))

    if key is not None:
        # имитируем нажатие пользователем: окно показываем, фокус, клавиша
        mng.window.deiconify()
        mng.window.update_idletasks()
        mng.window.focus_force()
        mng.window.update()
        try:
            mng.window.event_generate(key)
            mng.window.update()
        except Exception as e:
            # окно уничтожено внутри обработчика — это ожидаемо
            print(f'(update после закрытия: {type(e).__name__} — ожидаемо)')
    else:
        # «крестик»: обычное plt.close без метки — тоже отмена (тикет 04)
        plt.close(fig)
    return fig, ann, p0


# --- Раунд A: Esc — отмена -------------------------------------------------
fig, ann, p0 = round_editor('t6a', '<Escape>')
assert SAVE_CALLS == [], f'Esc записал json: сохранений {len(SAVE_CALLS)}'
assert not os.path.exists('t6a.json'), 'Esc создал json'
assert tuple(ann.get_position()) == p0, \
    f'Esc не откатил артиста: {ann.get_position()} != {p0}'
from matplotlib import _pylab_helpers
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Esc'
print('ok A: Esc — окно закрыто, json нет, артист откатан')

# --- Раунд B: крестик (plt.close) — отмена, как Esc -------------------------
SAVE_CALLS.clear()
fig, ann, p0 = round_editor('t6b', None)
assert SAVE_CALLS == [], f'крестик записал json: сохранений {len(SAVE_CALLS)}'
assert not os.path.exists('t6b.json'), 'крестик создал json'
assert tuple(ann.get_position()) == p0, \
    f'крестик не откатил артиста: {ann.get_position()} != {p0}'
print('ok B: plt.close (крестик) — отмена без json')

# --- Раунд C: Enter — сохранение ---------------------------------------------
SAVE_CALLS.clear()
fig, ann, p0 = round_editor('t6c', '<Return>')
assert SAVE_CALLS == [1], f'сохранений {len(SAVE_CALLS)}, ожидался 1'
data = json.load(open('t6c.json', encoding='utf-8'))['texts']
assert 'точка B' in data, 'нет ключа в json'
print('json =', data['точка B'])
print('ok C: Enter — сохранение')

# --- Раунд D: после Enter-сессии крестик всё равно отмена -------------------
# Регрессия ревью тикета 04: устаревший флаг _pycasso_close_save=True от
# прошлой Enter-сессии не должен превращать крестик в сохранение.
pycasso._reattach_figs([fig])
SAVE_CALLS.clear()
pycasso.interactive()
ann.set_position((0.8, 0.8))
plt.close(fig)
assert SAVE_CALLS == [], \
    f'устаревший флаг Enter вызвал сохранение: {len(SAVE_CALLS)}'
print('ok D: после Enter-сессии крестик снова отмена')

print('TEST6 OK: pyplot-окно (TkAgg) — Esc/крестик отмена, Enter сохранение')
