# SPDX-License-Identifier: GPL-2.0-or-later
import csv
from pathlib import Path
from qgis.PyQt.QtWidgets import (QAction, QDialog, QVBoxLayout, QHBoxLayout,
    QPushButton, QComboBox, QLabel, QLineEdit, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QFileDialog, QMessageBox)
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtCore import QVariant, Qt
from qgis.gui import QgsMapLayerComboBox, QgsFieldComboBox
from qgis.core import (QgsMapLayerProxyModel, QgsProject, QgsFeature, QgsField,
    QgsMemoryProviderUtils, QgsSymbol, QgsRendererCategory, QgsCategorizedSymbolRenderer)
from .core import PROFILES, COLORS, FIELDS, key, load

ROOT = Path(__file__).parent


class Plugin:
    def __init__(self, iface):
        self.iface = iface
        self.window = None

    def initGui(self):
        from .provider import Provider
        from qgis.core import QgsApplication
        self.provider = Provider()
        if not QgsApplication.processingRegistry().addProvider(self.provider):
            raise RuntimeError("NCPEM provider already loaded")
        self.action = QAction(QIcon(str(ROOT/'icon.png')), 'NCPEM', self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToVectorMenu('&NCPEM', self.action)
        self.iface.addToolBarIcon(self.action)

    def run(self):
        if self.window is None:
            self.window = Matrix(self.iface.mainWindow())
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def unload(self):
        from qgis.core import QgsApplication
        QgsApplication.processingRegistry().removeProvider(self.provider)
        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        self.iface.removePluginVectorMenu('&NCPEM', self.action)
        self.iface.removeToolBarIcon(self.action)
        self.action.deleteLater()


class Matrix(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('NCPEM | National Coastal Provincial Evidence Matrix')
        self.resize(900, 560)
        layout = QVBoxLayout(self)
        self.source = QLabel()
        self.source.setTextFormat(Qt.PlainText)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Province or code')
        self.profile, self.status, self.threshold = QComboBox(), QComboBox(), QComboBox()
        self.profile.addItems(PROFILES)
        self.status.addItems(['All'] + list(COLORS))
        self.threshold.addItems(['SE + ME', 'SE only'])
        self.summary = QLabel()
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(['Code','Province',*PROFILES,'Supported'])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.layer = QgsMapLayerComboBox()
        self.layer.setFilters(QgsMapLayerProxyModel.PolygonLayer)
        self.field = QgsFieldComboBox()
        self.layer.layerChanged.connect(self.field.setLayer)
        self.field.setLayer(self.layer.currentLayer())
        def line(*items):
            box = QHBoxLayout()
            layout.addLayout(box)
            for item in items:
                box.addWidget(item)
        def button(title, fn):
            widget = QPushButton(title)
            widget.setAutoDefault(False)
            widget.clicked.connect(fn)
            return widget
        line(button('Open CSV…', self.open_csv), self.source, button('Export visible CSV…', self.export))
        line(self.search, QLabel('Map profile'), self.profile, QLabel('Filter'), self.status,
             QLabel('Support'), self.threshold)
        layout.addWidget(self.summary)
        layout.addWidget(self.table)
        layout.addWidget(QLabel('SE strong   ·   ME moderate   ·   IE indicative   ·   NE not established   ·   NA outside scope'))
        line(QLabel('Polygons'), self.layer, QLabel('Province code'), self.field,
             button('Map visible rows', self.map_rows))
        self.notice = QLabel('Evidence strength describes documentation. Spatial dominance requires separate analysis.')
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.read(ROOT/'demo.csv')
        self.search.textChanged.connect(self.refresh)
        for combo in (self.profile, self.status, self.threshold):
            combo.currentIndexChanged.connect(self.refresh)

    def read(self, path):
        self.data = load(path)
        self.path = Path(path).resolve()
        self.source.setText(self.path.name + '  |  ' + str(len(self.data)) + ' records')
        self.search.clear()
        self.status.setCurrentIndex(0)
        self.refresh()

    def open_csv(self):
        path = QFileDialog.getOpenFileName(self, 'Open matrix', '', 'CSV (*.csv)')[0]
        if path:
            try:
                self.read(path)
            except (OSError, ValueError, csv.Error) as error:
                QMessageBox.warning(self, 'NCPEM', str(error))

    def refresh(self, *_):
        self.column = self.profile.currentIndex()+2
        query = self.search.text().strip().casefold()
        self.visible = {}
        allowed = {'SE'} if self.threshold.currentIndex() else {'SE','ME'}
        hits = total = multi = 0
        self.table.setRowCount(0)
        for code, row in self.data.items():
            if query not in ' '.join(row[:2]).casefold():
                continue
            if self.status.currentIndex() and self.status.currentText()!=row[self.column]:
                continue
            self.visible[code] = row
            n = sum(s in allowed for s in row[2:])
            total += 5 if row[2]!='NA' else 0
            hits += n
            multi += int(n>1)
            i = self.table.rowCount()
            self.table.insertRow(i)
            for j, value in enumerate(row + [str(n) if row[2]!='NA' else '—']):
                item = QTableWidgetItem(value)
                if 2 <= j <= 6:
                    item.setBackground(QColor(COLORS[value]))
                    item.setForeground(QColor('white' if value=='SE' else '#182633'))
                self.table.setItem(i,j,item)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, max(210,self.table.columnWidth(1)))
        self.summary.setText(f'{len(self.visible)} visible   |   {hits} of {total} applicable pairs supported   |   {multi} multi-profile provinces')

    def export(self):
        path = QFileDialog.getSaveFileName(self, 'Export matrix', 'profiles.csv','CSV (*.csv)')[0]
        if path:
            try:
                if Path(path).resolve()==self.path:
                    raise ValueError('Choose a different file from the input.')
                with open(path,'w',encoding='utf-8-sig',newline='') as out:
                    writer = csv.writer(out)
                    writer.writerow(FIELDS)
                    writer.writerows(self.visible.values())
                self.notice.setText('Exported seven matrix columns.')
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, 'NCPEM', str(error))

    def map_rows(self):
        try:
            layer = self.build(self.layer.currentLayer(), self.field.currentField())
            QgsProject.instance().addMapLayer(layer)
        except (ValueError, RuntimeError) as error:
            QMessageBox.warning(self, 'NCPEM', str(error))

    def build(self, src, field):
        if not src or field not in src.fields().names() or not self.visible:
            raise ValueError('Select a polygon layer, code field and at least one row.')
        profile = self.profile.currentText()
        fields = src.fields()
        name = 'ess_'+profile.lower()
        if fields.lookupField(name)>=0:
            raise ValueError('Use original polygons without '+name)
        fields.append(QgsField(name,QVariant.String))
        out = QgsMemoryProviderUtils.createMemoryLayer('NCPEM '+profile+' | '+self.path.name,
                                                       fields,src.wkbType(),src.crs())
        found = set()
        batch = []
        for f in src.getFeatures():
            try:
                code = key(f[field])
            except ValueError:
                continue
            if code in self.visible and f.hasGeometry():
                feature = QgsFeature(fields)
                feature.setGeometry(f.geometry())
                feature.setAttributes(f.attributes()+[self.visible[code][self.column]])
                batch.append(feature)
                found.add(code)
        if not batch or not out.dataProvider().addFeatures(batch)[0]:
            raise ValueError('No matching polygons written. Check province codes.')
        out.updateExtents()
        categories = []
        for status, color in COLORS.items():
            symbol = QgsSymbol.defaultSymbol(out.geometryType())
            symbol.setColor(QColor(color))
            categories.append(QgsRendererCategory(status,symbol,status))
        out.setRenderer(QgsCategorizedSymbolRenderer(name,categories))
        self.notice.setText(f'{len(found)} of {len(self.visible)} codes matched. {len(batch)} temporary polygons. Save the layer to retain it.')
        return out
