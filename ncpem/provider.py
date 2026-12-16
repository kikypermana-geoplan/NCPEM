# SPDX-License-Identifier: GPL-2.0-or-later
import csv
from qgis.core import (QgsProcessingProvider,QgsProcessingAlgorithm,QgsProcessingParameterBoolean,QgsProcessingParameterFile,
                       QgsProcessingParameterFolderDestination,QgsProcessingOutputFile,QgsProcessingException)
from .inventory import NCAIAlgorithm
from .workflow import run,FILES


class Review(QgsProcessingAlgorithm):
    def name(self): return 'review'
    def displayName(self): return '02–10 · Build matrix and sensitivity report'
    def createInstance(self): return Review()
    def shortHelpString(self):
        return 'Use a folder of reviewed CSVs. Optional NCAI inventory checks the 100 m selection against reviewed villages. Open matrix.csv from Vector → NCPEM. Required files: '+', '.join(FILES)

    def initAlgorithm(self,config=None):
        self.addParameter(QgsProcessingParameterFile('INPUT','Reviewed CSV folder',behavior=QgsProcessingParameterFile.Folder))
        self.addParameter(QgsProcessingParameterFile('RAW','01_desa_coastal_inventory.csv (100 m audit)',extension='csv',optional=True))
        self.addParameter(QgsProcessingParameterBoolean('CONFIRM','I confirm the supplied ESS decisions for this run',defaultValue=False))
        self.addParameter(QgsProcessingParameterFolderDestination('OUTPUT','Output parent folder'))
        self.addOutput(QgsProcessingOutputFile('MATRIX','Matrix CSV'))
        self.addOutput(QgsProcessingOutputFile('REPORT','HTML report'))

    def processAlgorithm(self,parameters,context,feedback):
        if not self.parameterAsBool(parameters,'CONFIRM',context):
            raise QgsProcessingException('Review the baseline and ReCZ decisions before confirming.')
        try:
            path=run(self.parameterAsFile(parameters,'INPUT',context),self.parameterAsString(parameters,'OUTPUT',context),
                     self.parameterAsFile(parameters,'RAW',context))
        except (ValueError,KeyError,TypeError,OSError,csv.Error) as exc:
            raise QgsProcessingException('Check input files and fields: '+str(exc)) from exc
        feedback.pushInfo(str(path))
        return dict(OUTPUT=str(path),MATRIX=str(path/'matrix.csv'),REPORT=str(path/'report.html'))


class Provider(QgsProcessingProvider):
    def id(self): return 'ncpem'
    def name(self): return 'NCPEM'
    def loadAlgorithms(self):
        self.addAlgorithm(NCAIAlgorithm())
        self.addAlgorithm(Review())
