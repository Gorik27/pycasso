"""Тест 5: фигура КРУПНЕЕ экрана — окно вписывается с сохранением пропорций."""
import os, sys, json
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '2000'
os.environ['_PYCASSO_DEBUG_GEOM'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

pycasso.init('t5')
# 3000x2000 px — крупнее экрана Xvfb 1600x1200 (как у пользователя: 3000x2000 на 1920x1080)
fig, ax = plt.subplots(figsize=(15, 10), dpi=200)
ax.plot([1, 2, 3, 4], [1, 4, 9, 16], lw=3, marker='o', ms=12)
ax.set_xlim(0.9, 4.1)
pycasso.annotate('Точка А', xy=(2, 4), xytext=(2.5, 4))
ann = pycasso.text(4.0, 16.0, 'texy', fontsize=20)

ORIG_SIZE = tuple(fig.get_size_inches())
ORIG_DPI = fig.get_dpi()
expected_aspect = ORIG_SIZE[0] / ORIG_SIZE[1]  # 1.5

# Во время сессии проверяем размер canvas (пропорции!) через хук сохранения:
seen = {}
orig_save = pycasso._save_positions
def spy_save():
    cw, ch = fig.canvas.get_width_height()
    seen['canvas'] = (cw, ch)
    seen['dpi'] = fig.get_dpi()
    seen['figsize'] = tuple(fig.get_size_inches())
    orig_save()
pycasso._save_positions = spy_save

pycasso.interactive()

# 1) пропорции canvas во время сессии = пропорциям figsize (ГЛАВНОЕ):
cw, ch = seen['canvas']
canvas_aspect = cw / ch
print(f'canvas in editor: {cw}x{ch}, aspect={canvas_aspect:.4f} (ожидалось ~{expected_aspect})')
assert abs(canvas_aspect - expected_aspect) < 0.01, \
    f'ПРОПОРЦИИ ИСКАЖЕНЫ: {canvas_aspect} vs {expected_aspect}'
# 2) dpi в сессии был уменьшен (окно влезло), но дюймы не менялись:
assert seen['dpi'] < ORIG_DPI, f"dpi не уменьшился: {seen['dpi']}"
assert abs(seen['figsize'][0] - ORIG_SIZE[0]) < 0.01, seen['figsize']
assert abs(seen['figsize'][1] - ORIG_SIZE[1]) < 0.01, seen['figsize']
# 3) окно влезло в экран 1600x1200:
import tkinter as tk
_r = tk.Tk(); sw, sh = _r.winfo_screenwidth(), _r.winfo_screenheight(); _r.destroy()
assert cw <= sw and ch <= sh, f'окно {cw}x{ch} больше экрана {sw}x{sh}'
# 4) после закрытия — исходные размер и dpi:
assert tuple(fig.get_size_inches()) == ORIG_SIZE, tuple(fig.get_size_inches())
assert fig.get_dpi() == ORIG_DPI, fig.get_dpi()
# 5) позиции сохранены и применяются заново:
data = json.load(open('t5.json', encoding='utf-8'))['texts']
assert 'texy' in data and 'Точка А' in data
print('positions:', data)
print('TEST5 OK: крупная фигура показана целиком, пропорции точные, '
      'после закрытия dpi/размер восстановлены')
