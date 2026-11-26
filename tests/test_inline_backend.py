"""Тест 3: полная имитация Spyder — inline-бэкенд matplotlib_inline."""
import os, sys, json
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '1500'
os.environ['_PYCASSO_DEBUG_GEOM'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('module://matplotlib_inline.backend_inline')
import matplotlib.pyplot as plt
import pycasso

print('backend:', matplotlib.get_backend())
pycasso.init('t3')
fig, ax = plt.subplots(figsize=(9, 5), dpi=110)
ax.plot([0, 1], [1, 2])
pycasso.annotate('Ag+', xy=(0.5, 1.5), xytext=(0.3, 1.8))
pycasso.text(0.1, 0.2, 'текст')

ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
pycasso.interactive()

assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
    ((tuple(fig.get_size_inches()), fig.get_dpi()), ORIG)
assert matplotlib.get_backend() == 'module://matplotlib_inline.backend_inline'

from matplotlib import _pylab_helpers
from matplotlib_inline.backend_inline import FigureCanvas as InlineCanvas
mng = [m for m in _pylab_helpers.Gcf.get_all_fig_managers()
       if m.canvas.figure is fig]
assert mng, 'фигура не зарегистрирована в pyplot после закрытия редактора'
assert isinstance(fig.canvas, InlineCanvas), type(fig.canvas)
print('inline canvas восстановлен:', type(fig.canvas).__name__)

plt.show()  # inline-show: должен отработать без ошибок (IPython 9.x установлен)
# NB: inline-show по умолчанию закрывает фигуры (InlineBackend.close_figures),
# поэтому после него canvas штатно заменяется на FigureCanvasBase — как и
# в чистом Jupyter/Spyder без pycasso.
print('TEST3 OK (имитация Spyder)')
