from qgis.core import (
    QgsVectorLayer, QgsField, QgsFeature,
    QgsGeometry, QgsPointXY, QgsProject,
    QgsSymbol, QgsSingleSymbolRenderer,
    QgsLineSymbol, QgsFillSymbol,
    QgsSimpleMarkerSymbolLayer,
    QgsSimpleLineSymbolLayer, QgsSimpleFillSymbolLayer,
    QgsPalLayerSettings,
    QgsVectorLayerSimpleLabeling, QgsTextFormat,
    QgsProperty, QgsUnitTypes, QgsWkbTypes
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor, QFont


def create_point_layer(name, floor=1):
    layer = QgsVectorLayer("Point?crs=EPSG:3857", name, "memory")
    pr = layer.dataProvider()
    pr.addAttributes([
        QgsField("id", QVariant.String),
        QgsField("floor", QVariant.Int),
        QgsField("name", QVariant.String),
        QgsField("type", QVariant.String),
        QgsField("color", QVariant.String),
    ])
    layer.updateFields()
    _apply_point_style(layer)
    _apply_labels(layer)
    return layer


def create_line_layer(name, floor=1):
    layer = QgsVectorLayer("LineString?crs=EPSG:3857", name, "memory")
    pr = layer.dataProvider()
    pr.addAttributes([
        QgsField("id", QVariant.String),
        QgsField("floor", QVariant.Int),
        QgsField("name", QVariant.String),
        QgsField("type", QVariant.String),
        QgsField("width", QVariant.Double),
        QgsField("color", QVariant.String),
        QgsField("stroke_width", QVariant.Double),
    ])
    layer.updateFields()
    _apply_line_style(layer)
    _apply_labels(layer)
    return layer


def create_polygon_layer(name, floor=1):
    layer = QgsVectorLayer("Polygon?crs=EPSG:3857", name, "memory")
    pr = layer.dataProvider()
    pr.addAttributes([
        QgsField("id", QVariant.String),
        QgsField("floor", QVariant.Int),
        QgsField("name", QVariant.String),
        QgsField("type", QVariant.String),
        QgsField("area", QVariant.Double),
        QgsField("color", QVariant.String),
        QgsField("stroke_width", QVariant.Double),
    ])
    layer.updateFields()
    _apply_polygon_style(layer)
    _apply_labels(layer)
    return layer


def _apply_point_style(layer):
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    symbol.deleteSymbolLayer(0)
    marker = QgsSimpleMarkerSymbolLayer()
    marker.setShape(QgsSimpleMarkerSymbolLayer.Circle)
    marker.setSize(4.0)
    marker.setColor(QColor("#185FA5"))
    marker.setStrokeColor(QColor("#FFFFFF"))
    marker.setStrokeWidth(0.6)
    marker.setDataDefinedProperty(
        QgsSimpleMarkerSymbolLayer.PropertyFillColor,
        QgsProperty.fromExpression(
            "if(\"color\" IS NOT NULL AND \"color\" != '', \"color\", '#185FA5')"
        )
    )
    symbol.appendSymbolLayer(marker)
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.emitStyleChanged()
    layer.triggerRepaint()


def _apply_line_style(layer, stroke_width=1.5, color=""):
    effective_color = color if color else "#1D9E75"
    sw = max(0.1, float(stroke_width))
    sl = QgsSimpleLineSymbolLayer()
    sl.setColor(QColor(effective_color))
    sl.setWidth(sw)
    sl.setWidthUnit(QgsUnitTypes.RenderMillimeters)
    symbol = QgsLineSymbol()
    symbol.changeSymbolLayer(0, sl)
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.emitStyleChanged()
    layer.triggerRepaint()


def _apply_polygon_style(layer, stroke_width=1.5, color=""):
    effective_color = color if color else "#185FA5"
    sw = max(0.1, float(stroke_width))
    sl = QgsSimpleFillSymbolLayer()
    sl.setFillColor(QColor(55, 138, 221, 50))
    sl.setStrokeColor(QColor(effective_color))
    sl.setStrokeWidth(sw)
    sl.setStrokeWidthUnit(QgsUnitTypes.RenderMillimeters)
    symbol = QgsFillSymbol()
    symbol.changeSymbolLayer(0, sl)
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.emitStyleChanged()
    layer.triggerRepaint()


def _apply_labels(layer):
    settings = QgsPalLayerSettings()
    settings.fieldName = "id"
    settings.enabled = True
    # Для линий размещение по умолчанию (AroundPoint) не даёт подписей —
    # нужно размещение вдоль линии
    if layer.geometryType() == QgsWkbTypes.LineGeometry:
        settings.placement = QgsPalLayerSettings.Line
    text_format = QgsTextFormat()
    text_format.setFont(QFont("Arial", 8))
    text_format.setSize(8)
    text_format.setColor(QColor("#0C447C"))
    from qgis.core import QgsTextBackgroundSettings
    bg = QgsTextBackgroundSettings()
    bg.setEnabled(True)
    bg.setFillColor(QColor(255, 255, 255, 180))
    bg.setStrokeColor(QColor("#185FA5"))
    bg.setStrokeWidth(0.3)
    text_format.setBackground(bg)
    settings.setFormat(text_format)
    settings.offsetUnits = QgsUnitTypes.RenderPixels
    settings.xOffset = 6
    settings.yOffset = -6
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def add_point_to_layer(layer, x, y, obj_id, floor=1):
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
    feature.setAttribute("id", obj_id)
    feature.setAttribute("floor", floor)
    feature.setAttribute("name", "")
    feature.setAttribute("type", "")
    feature.setAttribute("color", "")
    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    layer.triggerRepaint()
    return feature


def add_line_to_layer(layer, points, obj_id, floor=1):
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPolylineXY(points))
    feature.setAttribute("id", obj_id)
    feature.setAttribute("floor", floor)
    feature.setAttribute("name", "")
    feature.setAttribute("type", "")
    feature.setAttribute("width", 0.0)
    feature.setAttribute("color", "")
    feature.setAttribute("stroke_width", 1.5)
    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    layer.triggerRepaint()
    return feature


def add_polygon_to_layer(layer, points, obj_id, floor=1):
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPolygonXY([points]))
    feature.setAttribute("id", obj_id)
    feature.setAttribute("floor", floor)
    feature.setAttribute("name", "")
    feature.setAttribute("type", "")
    feature.setAttribute("area", 0.0)
    feature.setAttribute("color", "")
    feature.setAttribute("stroke_width", 1.5)
    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    layer.triggerRepaint()
    return feature


def apply_color_to_feature(layer, hex_color, stroke_width=None):
    try:
        sw = max(0.1, float(stroke_width)) if stroke_width is not None else 1.5
    except (TypeError, ValueError):
        sw = 1.5
    geom_type = layer.geometryType()
    if geom_type == QgsWkbTypes.PointGeometry:
        _apply_point_style(layer)
    elif geom_type == QgsWkbTypes.LineGeometry:
        _apply_line_style(layer, sw, hex_color)
    elif geom_type == QgsWkbTypes.PolygonGeometry:
        _apply_polygon_style(layer, sw, hex_color)
    layer.triggerRepaint()
