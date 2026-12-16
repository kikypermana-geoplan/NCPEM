import sys
from qgis.core import QgsApplication, QgsVectorLayer, QgsFeature, QgsGeometry
from qgis.PyQt.QtWidgets import QMainWindow
app=QgsApplication([],True)
app.initQgis()
from ncpem import classFactory
class Host:
    main=QMainWindow()
    def mainWindow(self): return self.main
    def addPluginToVectorMenu(self,*a): pass
    removePluginVectorMenu=addToolBarIcon=removeToolBarIcon=addPluginToVectorMenu
plugin=classFactory(Host())
plugin.initGui()
plugin.run()
w=plugin.window
assert len(w.visible)==3
layer=QgsVectorLayer('Polygon?crs=EPSG:4326&field=code:integer','test','memory')
f=QgsFeature(layer.fields())
f.setAttributes([1])
f.setGeometry(QgsGeometry.fromWkt('POLYGON((0 0,1 0,1 1,0 1,0 0))'))
assert layer.dataProvider().addFeatures([f])[0]
out=w.build(layer,'code')
assert next(out.getFeatures())['ess_mcz']=='ME' and len(out.renderer().categories())==5
assert len(layer.fields())==1
if len(sys.argv)>1:
    w.read(sys.argv[1])
    print(w.summary.text())
    assert '110 of 185' in w.summary.text() and '35 multi' in w.summary.text()
    w.threshold.setCurrentIndex(1)
    assert '52 of 185' in w.summary.text()
    w.profile.setCurrentIndex(4)
    w.status.setCurrentText('SE')
    assert len(w.visible)==4
    w.search.setText('Maluku')
    assert len(w.visible)==1
assert len(plugin.provider.algorithms())==2
if len(sys.argv)>2:
    from qgis.core import QgsProcessingContext,QgsProcessingFeedback
    import tempfile
    alg=plugin.provider.algorithm("review").createInstance()
    alg.initAlgorithm()
    result=alg.processAlgorithm(dict(INPUT=sys.argv[2],CONFIRM=True,RAW=sys.argv[3],OUTPUT=tempfile.mkdtemp()),QgsProcessingContext(),QgsProcessingFeedback())
    import csv,json,pathlib
    def records(path):
        with open(path,encoding="utf-8-sig") as f:return list(csv.DictReader(f))
    out=pathlib.Path(result["MATRIX"])
    assert records(out)==records(sys.argv[1]) or all(all(a[k]==b[k] for k in ("Kode_BIG","MCZ_status","RCZ_status","SICZ_status","HTCZ_status","ReCZ_status","Profil_didukung_SE_ME")) for a,b in zip(records(out),records(sys.argv[1]),strict=True))
    assert [int(r["total"]) for r in records(out.parent/"scenarios.csv")]==[110,52,85,42,108]
    print(out)
plugin.unload()
print('PASS')
