# PYCASSO

Package for interactive editing of text and annotations in `pyplot`.

## Installation
```#python
cd pycasso_pyplot 
python -m pip install -e .
```
## Usage

Replace `pyplot` `figure` and  `text`, `annotate` with `pycasso` ones. Add `pcs.interactive()` before `plt.show()` or `plt.savefig(...)` to open interactive editor. 
```#python
import pycasso as pcs
from matplotlib import pyplot as plt

pcs.figure("my_pycasso_plot", dpi=500)
plt.plot(x, y)
pcs.text(x[0], y[0], "first point of data")
pcs.interactive()
plt.show()
```
In interactive editor put all `pycasso` objects on the apropriate positions and fit its scale. Then press `Enter`. Interactive editor supports `Ctrl`+`Z` and `Ctrl` + `Y`. Press `Esc` to cancel changes. When all is done you can comment or remove `pcs.interactive()` from code. 
## Example
`example.py`

## Notes
Tested on windows 10 in spyder6 and VSCode (cmd)