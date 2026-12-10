# PYCASSO

Package for interactive editing of text, annotations and inset axes in `pyplot`.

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
pcs.inset_axes([0.55, 0.55, 0.3, 0.3], ax=plt.gca(), name="zoom")
pcs.interactive()
plt.show()
```
In interactive editor put all `pycasso` objects on the apropriate positions and fit its scale. Then press `Enter`. Interactive editor supports `Ctrl`+`Z` and `Ctrl` + `Y`. Press `Esc` to cancel changes. When all is done you can comment or remove `pcs.interactive()` from code. 

### Inset axes
`pcs.inset_axes(bounds, ax=..., name="zoom")` creates a child axes of `ax`; `bounds = [x0, y0, w, h]` are fractions of the parent axes. `name` is required and unique per session. In the editor drag the inset body to move it, or drag one of its four corner squares to resize it: width and height change independently, `Shift` keeps the aspect ratio (hold it before starting the drag), and each side cannot become smaller than 5% of the parent axes. A `Ctrl`+click adds the inset to a multi-selection and moves/resizes it together with the selected texts. The rectangle is written to `<session>.json` automatically (`offset` and `size_scale`), so a repeated run restores it.

Limitations: with `aspect="equal"` the editor frame and hit area follow the requested `bounds`, which can differ from the visible content; an inset dragged outside the figure is saved as is (normal `savefig()` crops it, `bbox_inches="tight"` expands the canvas); `indicate_inset_zoom` connectors are not updated after resizing, and moving an inset only shifts the connector endpoints — the set of visible connectors is computed when they are created.

## Example
`example.py`

## Notes
Tested on windows 10 in spyder6 and VSCode (cmd)