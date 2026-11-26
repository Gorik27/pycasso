"""Тест 6: выход по Esc из pyplot-окна на интерактивном backend'е
(TkAgg): окно открывает сам plt.show(), Esc вешается через
_bind_escape_to_tk_windows и закрывает окно тем же путём, что и крестик
(plt.close -> close_event -> сохранение позиций).
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t6.json'):
    os.remove('t6.json')
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import pycasso

pycasso.init('t6')
fig, ax = plt.subplots(figsize=(6, 4), dpi=100)
ax.plot([0, 1], [0, 1])
ann = pycasso.annotate('точка B', xy=(0.4, 0.4), xytext=(0.4, 0.4))

SAVE_CALLS = []
_ORIG_SAVE = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _ORIG_SAVE())[1]

# backend уже интерактивный -> ветка pin: drag + привязка Esc
pycasso.interactive()

from matplotlib import _pylab_helpers
mng = fig.canvas.manager
assert mng is not None, 'менеджер окна не создан'

# имитируем нажатие Esc пользователем: окно сначала показываем
# (в реальном скрипте его показывает plt.show), затем фокус и Esc
mng.window.deiconify()
mng.window.update_idletasks()
mng.window.focus_force()
mng.window.update()
try:
    mng.window.event_generate('<Escape>')
    mng.window.update()
except Exception as e:
    # окно уничтожено внутри обработчика — это ожидаемо
    print(f'(update после закрытия: {type(e).__name__} — ожидаемо)')

assert SAVE_CALLS == [1], f'сохранений {len(SAVE_CALLS)}, ожидался 1'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Esc'
data = json.load(open('t6.json', encoding='utf-8'))
assert 'точка B' in data, 'нет ключа в json'
print('json =', data['точка B'])
print('TEST6 OK: Esc закрывает pyplot-окно (TkAgg) и сохраняет json')
