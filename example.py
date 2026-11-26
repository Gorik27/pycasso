import pycasso as pltc
import matplotlib.pyplot as plt


pltc.figure("plot_name", dpi=500) # will save (and load) properties to (from) file "plot_name.json" 
# alternative: plt.figure(dpi=500); pltc.init("plot_name")

ax1 = plt.subplot(121)
ax2 = plt.subplot(122)
ax1.plot([1, 2, 3, 4], [1, 4, 9, 16], 'o-')
ax2.plot([1, 2, 3, 4], [1, 4, 9, 16], 'o-')

pltc.annotate("Точка A", xy=(2, 4), arrowprops=dict(arrowstyle="->")) # use current active axis
pltc.annotate("Точка Б", xy=(3, 9), arrowprops=dict(arrowstyle="->"), ax=ax1)
pltc.text(1, 2, "text 1")
pltc.text(3.5, 14, "text 2", ax=ax1)

pltc.interactive()  # comment this line if don't want to change positions of text
plt.show()
