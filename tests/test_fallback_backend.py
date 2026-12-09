"""Тест 4: запасной путь (переключение backend на TkAgg) по-прежнему работает."""
import os, sys, json
os.environ.pop('_PYCASSO_AUTOCLOSE_MS', None)
os.environ.pop('_PYCASSO_DEBUG_GEOM', None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

pycasso.init('t4')
fig, ax = plt.subplots(figsize=(7, 5), dpi=100)
ax.plot([0, 1], [0, 1])
pycasso.annotate('Ag', xy=(0.5, 0.5), xytext=(0.4, 0.6))

ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())

# Форсируем запасной путь: "Tk недоступен" и TkAgg вместо недоступного
# в песочнице Qt; автозакрытие окна менеджера через 1.2 с.
pycasso._run_bare_editor = lambda: False
pycasso._pick_interactive_backend = lambda: 'TkAgg'
orig_show = plt.show
def fake_show(*a, **k):
    mng = fig.canvas.manager
    def autoclose():
        # автозакрытие = Enter (тикет 04): без метки close_event — отмена
        fig._pycasso_close_save = True
        mng.window.destroy()
    mng.window.after(1200, autoclose)
    return orig_show(*a, **k)
plt.show = fake_show

pycasso.interactive()

assert matplotlib.get_backend().lower() == 'agg', matplotlib.get_backend()
assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
    ((tuple(fig.get_size_inches()), fig.get_dpi()), ORIG)
data = json.load(open('t4.json', encoding='utf-8'))['texts']
assert 'Ag' in data
from matplotlib import _pylab_helpers
assert any(m.canvas.figure is fig
           for m in _pylab_helpers.Gcf.get_all_fig_managers())
fig.savefig('t4_final.png', dpi=ORIG[1])
print('TEST4 OK: запасной путь работает, геометрия восстановлена')
