from qgis.core import (
    QgsVectorLayer, QgsField, QgsFeature,
    QgsGeometry, QgsPointXY, QgsProject,
    QgsSymbol, QgsRendererCategory, QgsCategorizedSymbolRenderer,
    QgsSimpleMarkerSymbolLayer, QgsPalLayerSettings,
    QgsVectorLayerSimpleLabeling, QgsTextFormat
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor, QFont


def create_point_layer(name: str, floor: int = 1) -> QgsVectorLayer:
    """Создаёт векторный слой для точек с символикой и подписями."""
    layer = QgsVectorLayer("Point?crs=EPSG:3857", name, "memory")

    pr = layer.dataProvider()
    pr.addAttributes([
        QgsField("id",    QVariant.String),
        QgsField("floor", QVariant.Int),
        QgsField("name",  QVariant.String),
        QgsField("type",  QVariant.String),
        QgsField("color", QVariant.String),
    ])
    layer.updateFields()

    # Стиль точек
    _apply_point_style(layer)

    # Подписи
    _apply_point_labels(layer)

    return layer


def _apply_point_style(layer: QgsVectorLayer):
    """Круглый маркер с обводкой."""
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    marker = symbol.symbolLayer(0)

    marker.setShape(QgsSimpleMarkerSymbolLayer.Circle)
    marker.setSize(4.0)
    marker.setColor(QColor("#185FA5"))
    marker.setStrokeColor(QColor("#FFFFFF"))
    marker.setStrokeWidth(0.6)

    layer.setRenderer(layer.renderer().__class__(symbol) if layer.renderer() else None)

    # Простой рендерер
    from qgis.core import QgsSingleSymbolRenderer
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.triggerRepaint()


def _apply_point_labels(layer: QgsVectorLayer):
    """Подписи объектов — атрибут id."""
    settings = QgsPalLayerSettings()
    settings.fieldName = "id"
    settings.enabled = True

    # Формат текста
    text_format = QgsTextFormat()
    text_format.setFont(QFont("Arial", 8))
    text_format.setSize(8)
    text_format.setColor(QColor("#0C447C"))

    # Фон подписи
    from qgis.core import QgsTextBackgroundSettings
    bg = QgsTextBackgroundSettings()
    bg.setEnabled(True)
    bg.setFillColor(QColor(255, 255, 255, 180))
    bg.setStrokeColor(QColor("#185FA5"))
    bg.setStrokeWidth(0.3)
    text_format.setBackground(bg)

    settings.setFormat(text_format)

    # Смещение подписи от точки
    from qgis.core import QgsUnitTypes
    settings.offsetUnits = QgsUnitTypes.RenderPixels
    settings.xOffset = 6
    settings.yOffset = -6

    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def add_point_to_layer(layer: QgsVectorLayer, x: float, y: float,
                        obj_id: str, floor: int = 1) -> QgsFeature:
    """Добавляет точку в слой."""
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
    feature.setAttribute("id",    obj_id)
    feature.setAttribute("floor", floor)
    feature.setAttribute("name",  "")
    feature.setAttribute("type",  "")
    feature.setAttribute("color", "")

    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    layer.triggerRepaint()
    return feature


def apply_color_to_feature(layer: QgsVectorLayer, obj_id: str, hex_color: str):
    """Меняет цвет конкретного объекта через data-defined override."""
    from qgis.core import (
        QgsSymbol, QgsSingleSymbolRenderer,
        QgsProperty, QgsSimpleMarkerSymbolLayer
    )

    # Используем data-defined цвет из атрибута color
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    marker = symbol.symbolLayer(0)
    marker.setShape(QgsSimpleMarkerSymbolLayer.Circle)
    marker.setSize(4.0)
    marker.setStrokeColor(QColor("#FFFFFF"))
    marker.setStrokeWidth(0.6)

    # Выражение: если color заполнен — используем его, иначе дефолтный
    marker.setDataDefinedProperty(
        QgsSimpleMarkerSymbolLayer.PropertyFillColor,
        QgsProperty.fromExpression(
            'if("color" IS NOT NULL AND "color" != \'\', "color", \'#185FA5\')'
        )
    )

    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.triggerRepaint()