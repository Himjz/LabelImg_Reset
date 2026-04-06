from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPen, QPainterPath, QFont

from libs.utils import distance

# 全局常量保持不变
DEFAULT_LINE_COLOR = QColor(0, 255, 0, 128)
DEFAULT_FILL_COLOR = QColor(255, 0, 128)
DEFAULT_SELECT_LINE_COLOR = QColor(255, 255, 255)
DEFAULT_SELECT_FILL_COLOR = QColor(0, 128, 255, 155)
DEFAULT_VERTEX_FILL_COLOR = QColor(0, 255, 0, 255)
DEFAULT_HVERTEX_FILL_COLOR = QColor(255, 0, 0)


class Shape(object):
    # 原有基础形状类（保持不变）
    P_SQUARE, P_ROUND = range(2)
    MOVE_VERTEX, NEAR_VERTEX = range(2)

    line_color = DEFAULT_LINE_COLOR
    fill_color = DEFAULT_FILL_COLOR
    select_line_color = DEFAULT_SELECT_LINE_COLOR
    select_fill_color = DEFAULT_SELECT_FILL_COLOR
    vertex_fill_color = DEFAULT_VERTEX_FILL_COLOR
    h_vertex_fill_color = DEFAULT_HVERTEX_FILL_COLOR
    point_type = P_ROUND
    point_size = 16
    scale = 1.0
    label_font_size = 8

    def __init__(self, label=None, line_color=None, difficult=False, paint_label=False):
        self.label = label
        self.points = []
        self.fill = False
        self.selected = False
        self.difficult = difficult
        self.paint_label = paint_label
        self._highlight_index = None
        self._highlight_mode = self.NEAR_VERTEX
        self._highlight_settings = {
            self.NEAR_VERTEX: (4, self.P_ROUND),
            self.MOVE_VERTEX: (1.5, self.P_SQUARE),
        }
        self._closed = False

        if line_color is not None:
            self.line_color = line_color

    def close(self):
        self._closed = True

    def reach_max_points(self):
        return False  # 基础类不限制点数，由子类重写

    def add_point(self, point):
        self.points.append(point)

    def pop_point(self):
        if self.points:
            return self.points.pop()
        return None

    def is_closed(self):
        return self._closed

    def set_open(self):
        self._closed = False

    def paint(self, painter):
        # 原有绘制逻辑（保持不变）
        if self.points:
            color = self.select_line_color if self.selected else self.line_color
            pen = QPen(color)
            pen.setWidth(max(1, int(round(2.0 / self.scale))))
            painter.setPen(pen)

            line_path = QPainterPath()
            vertex_path = QPainterPath()

            line_path.moveTo(self.points[0])
            for i, p in enumerate(self.points):
                line_path.lineTo(p)
                self.draw_vertex(vertex_path, i)
            if self.is_closed():
                line_path.lineTo(self.points[0])

            painter.drawPath(line_path)
            painter.drawPath(vertex_path)
            painter.fillPath(vertex_path, self.vertex_fill_color)

            if self.paint_label and self.label:
                min_x = min(p.x() for p in self.points)
                min_y = min(p.y() for p in self.points)
                min_y_label = int(1.25 * self.label_font_size)
                if min_y < min_y_label:
                    min_y += min_y_label
                font = QFont()
                font.setPointSize(self.label_font_size)
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(int(min_x), int(min_y), self.label)

            if self.fill:
                color = self.select_fill_color if self.selected else self.fill_color
                painter.fillPath(line_path, color)

    def draw_vertex(self, path, i):
        # 原有顶点绘制逻辑（保持不变）
        d = self.point_size / self.scale
        shape = self.point_type
        point = self.points[i]
        if i == self._highlight_index:
            size, shape = self._highlight_settings[self._highlight_mode]
            d *= size
        self.vertex_fill_color = self.h_vertex_fill_color if self._highlight_index is not None else Shape.vertex_fill_color
        if shape == self.P_SQUARE:
            path.addRect(point.x() - d/2, point.y() - d/2, d, d)
        elif shape == self.P_ROUND:
            path.addEllipse(point, d/2.0, d/2.0)

    def nearest_vertex(self, point, epsilon):
        # 原有顶点检测逻辑（保持不变）
        index = None
        for i, p in enumerate(self.points):
            dist = distance(p - point)
            if dist <= epsilon:
                index = i
                epsilon = dist
        return index

    def contains_point(self, point):
        return self.make_path().contains(point)

    def make_path(self):
        path = QPainterPath(self.points[0])
        for p in self.points[1:]:
            path.lineTo(p)
        return path

    def bounding_rect(self):
        return self.make_path().boundingRect()

    def move_by(self, offset):
        self.points = [p + offset for p in self.points]

    def move_vertex_by(self, i, offset):
        self.points[i] = self.points[i] + offset

    def highlight_vertex(self, i, action):
        self._highlight_index = i
        self._highlight_mode = action

    def highlight_clear(self):
        self._highlight_index = None

    def copy(self):
        shape = Shape("%s" % self.label)
        shape.points = [p for p in self.points]
        shape.fill = self.fill
        shape.selected = self.selected
        shape._closed = self._closed
        if self.line_color != Shape.line_color:
            shape.line_color = self.line_color
        if self.fill_color != Shape.fill_color:
            shape.fill_color = self.fill_color
        shape.difficult = self.difficult
        return shape

    def __len__(self):
        return len(self.points)

    def __getitem__(self, key):
        return self.points[key]

    def __setitem__(self, key, value):
        self.points[key] = value


# 新增多边形标注类（继承自基础Shape类）
class PolygonShape(Shape):
    def __init__(self, label=None, line_color=None, difficult=False, paint_label=True):
        super().__init__(label=label, line_color=line_color, difficult=difficult, paint_label=paint_label)
        self.fill = True  # 多边形默认填充

    def reach_max_points(self):
        """多边形不限制顶点数量（与矩形等形状区分）"""
        return False  # 取消原Shape类中可能的点数限制

    def close(self):
        """关闭多边形时确保至少3个顶点"""
        if len(self.points) >= 3:
            super().close()
            return True
        return False  # 顶点不足时无法关闭

    def to_xml(self):
        """转换为VOC格式XML片段（新增方法）"""
        if not self.is_closed():
            return ""  # 未闭合的多边形不保存
        xml = [
            f'    <object>',
            f'        <name>{self.label}</name>',
            f'        <difficult>{int(self.difficult)}</difficult>',
            f'        <polygon>'
        ]
        for p in self.points:
            xml.append(f'            <point x="{p.x():.1f}" y="{p.y():.1f}"/>')
        xml.append('        </polygon>')
        xml.append('    </object>')
        return '\n'.join(xml)

    def scale(self, scale_x, scale_y):
        """缩放多边形顶点（新增方法，用于图像缩放时同步调整）"""
        self.points = [QPointF(p.x() * scale_x, p.y() * scale_y) for p in self.points]

    def copy(self):
        """重写复制方法，确保返回PolygonShape实例"""
        shape = PolygonShape(label=self.label)
        shape.points = [p for p in self.points]
        shape.fill = self.fill
        shape.selected = self.selected
        shape._closed = self._closed
        shape.line_color = self.line_color if self.line_color != Shape.line_color else None
        shape.fill_color = self.fill_color if self.fill_color != Shape.fill_color else None
        shape.difficult = self.difficult
        return shape


# 工具函数：判断形状类型（新增）
def is_polygon(shape):
    return isinstance(shape, PolygonShape)

def is_rect(shape):
    # 假设原有矩形类为RectShape，此处根据实际情况修改
    return hasattr(shape, 'xmin') and hasattr(shape, 'xmax')  # 示例判断逻辑