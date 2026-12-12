from unittest.mock import patch
import tempfile, os
import editor as e
from pathlib import Path

app=e.QApplication([])
w=e.w=e.Window()
with tempfile.TemporaryDirectory() as folder:
    src=Path(folder)/'Исходный.pdf'
    dest=Path(folder)/'Копия.pdf'
    with e.pdf.open() as d:
        d.new_page()
        d.save(src)
    before=src.read_bytes()
    w.open(str(src))
    w.change(lambda p:p.set_rotation(90))
    with patch.object(e.QFileDialog,'exec',return_value=0):
        assert not w.save_as() and w.path==str(src)
    with patch.object(e.QFileDialog,'exec',return_value=1),patch.object(e.QFileDialog,'selectedFiles',return_value=[str(dest)]):
        assert w.save_as()
    assert e.pdf.open(dest)[0].rotation==90
    w.change(lambda p:p.set_rotation(180))
    assert w.save() and src.read_bytes()==before
    assert e.pdf.open(dest)[0].rotation==180
print('Save As OK')
