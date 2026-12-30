# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files
root=Path(SPECPATH)
src=root/"src"
assets=[(str(p),p.name) for p in (root/"assets",root/"templates")]
a=Analysis([str(src/"main.py")],pathex=[str(src)],datas=assets+collect_data_files("trimesh"),hiddenimports=["PySide6.QtNetwork","scipy.spatial.transform._rotation","trimesh.exchange.gltf"],excludes=["setuptools","pkg_resources","tkinter","matplotlib","IPython","pytest","notebook","PyQt5","PyQt6","PySide2","pandas","sympy","torch"])
pyz=PYZ(a.pure)
single=EXE(pyz,a.scripts,a.binaries,a.datas,[],name="FlightScope_Single",console=False,upx=False)
app=EXE(pyz,a.scripts,[],exclude_binaries=True,name="FlightScope",console=False,upx=False)
package=COLLECT(app,a.binaries,a.datas,name="FlightScope_Portable",upx=False)
