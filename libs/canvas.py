from PySide6.QtGui import *
from PySide6.QtCore import *
from PySide6.QtWidgets import *
from libs.shape import Shape, PolygonShape
from libs.utils import distance

RECTANGLE, POLYGON = range(2)
CURSOR_DEFAULT = Qt.ArrowCursor
CURSOR_POINT = Qt.PointingHandCursor
CURSOR_DRAW = Qt.CrossCursor
CURSOR_MOVE = Qt.ClosedHandCursor
CURSOR_GRAB = Qt.OpenHandCursor


class Canvas(QWidget):
    zoomRequest = Signal(int)
    lightRequest = Signal(int)
    scrollRequest = Signal(int, int)
    newShape = Signal()
    selectionChanged = Signal(bool)
    shapeMoved = Signal()
    drawingPolygon = Signal(bool)

    CREATE, EDIT = list(range(2))

    epsilon = 24.0

    def __init__(self, *args, **kwargs):
        super(Canvas, self).__init__(*args, **kwargs)
        # 初始化本地状态
        self.mode = self.EDIT  # 模式：编辑/创建
        self.shapes = []  # 存储所有标注形状
        self.current = None  # 当前正在绘制的形状（矩形/多边形）
        self.selected_shape = None  # 当前选中的形状
        self.selected_shape_copy = None  # 复制的形状（用于拖拽复制）

        # 绘制颜色配置
        self.drawing_line_color = QColor(0, 0, 255)
        self.drawing_rect_color = QColor(0, 0, 255)
        self.line = Shape(line_color=self.drawing_line_color)  # 临时线条（辅助绘制）

        self.prev_point = QPointF()  # 上一个鼠标位置
        self.offsets = (QPointF(), QPointF())  # 形状偏移量（用于移动）
        self.scale = 1.0  # 缩放比例
        self.overlay_color = QColor(0, 0, 0, 0)  # 叠加层颜色（透明）
        self.label_font_size = 8  # 标签字体大小

        self.pixmap = QPixmap()  # 加载的图像
        self.visible = {}  # 形状可见性映射
        self._hide_background = False  # 是否隐藏背景形状
        self.hide_background = False  # 背景背景开关

        self.h_shape = None  # 高亮的形状
        self.h_vertex = None  # 高亮的顶点
        self._painter = QPainter()  # 绘图工具
        self._cursor = CURSOR_DEFAULT  # 当前光标样式

        self.menus = (QMenu(), QMenu())  # 右键菜单
        self.setMouseTracking(True)  # 启用鼠标跟踪
        self.setFocusPolicy(Qt.WheelFocus)  # 焦点策略
        self.verified = False  # 是否验证通过
        self.draw_square = False  # 是否绘制正方形

        self.pan_initial_pos = QPoint()  # 平移起始位置

        self.drawing_mode = RECTANGLE  # 默认矩形模式

    def set_drawing_mode(self, mode):
        self.drawing_mode = mode
        self.current = None  # 切换模式时清空当前绘制
        self.update()

    def set_drawing_color(self, qcolor):
        self.drawing_line_color = qcolor
        self.drawing_rect_color = qcolor

    def enterEvent(self, ev):
        self.override_cursor(self._cursor)

    def leaveEvent(self, ev):
        self.restore_cursor()

    def focusOutEvent(self, ev):
        self.restore_cursor()

    def isVisible(self, shape):
        return self.visible.get(shape, True)

    def drawing(self):
        return self.mode == self.CREATE

    def editing(self):
        return self.mode == self.EDIT

    def set_editing(self, value=True):
        self.mode = self.EDIT if value else self.CREATE
        if not value:  # Create
            self.un_highlight()
            self.de_select_shape()
        self.prev_point = QPointF()
        self.repaint()

    def un_highlight(self, shape=None):
        if shape == None or shape == self.h_shape:
            if self.h_shape:
                self.h_shape.highlight_clear()
            self.h_vertex = self.h_shape = None

    def selected_vertex(self):
        return self.h_vertex is not None

    def mouseMoveEvent(self, ev):
        """Update line with last point and current coordinates."""
        pos = self.transform_pos(ev.pos())

        # 状态 bar 坐标更新（保持不变）
        window = self.parent().window()
        if window.file_path is not None:
            self.parent().window().label_coordinates.setText(
                'X: %d; Y: %d' % (pos.x(), pos.y()))

        # 多边形绘制时的实时反馈
        if self.drawing() and self.drawing_mode == POLYGON and self.current:
            self.override_cursor(CURSOR_DRAW)
            self.line.points = [self.current.points[-1], pos]  # 显示当前顶点到鼠标的连线
            self.update()
            return

        # 原有矩形绘制/编辑逻辑（保持不变）
        if self.drawing() and self.drawing_mode == RECTANGLE:
            self.override_cursor(CURSOR_DRAW)
            if self.current:
                current_width = abs(self.current[0].x() - pos.x())
                current_height = abs(self.current[0].y() - pos.y())
                self.parent().window().label_coordinates.setText(
                    'Width: %d, Height: %d / X: %d; Y: %d' % (current_width, current_height, pos.x(), pos.y()))

                if self.out_of_pixmap(pos):
                    size = self.pixmap.size()
                    clipped_x = min(max(0, pos.x()), size.width())
                    clipped_y = min(max(0, pos.y()), size.height())
                    pos = QPointF(clipped_x, clipped_y)
                elif len(self.current) > 1 and self.close_enough(pos, self.current[0]):
                    pos = self.current[0]
                    self.current.highlight_vertex(0, Shape.NEAR_VERTEX)

                if self.draw_square:
                    init_pos = self.current[0]
                    min_x, min_y = init_pos.x(), init_pos.y()
                    min_size = min(abs(pos.x() - min_x), abs(pos.y() - min_y))
                    direction_x = -1 if pos.x() - min_x < 0 else 1
                    direction_y = -1 if pos.y() - min_y < 0 else 1
                    self.line[1] = QPointF(min_x + direction_x * min_size, min_y + direction_y * min_size)
                else:
                    self.line[1] = pos

                self.prev_point = QPointF()
                self.current.highlight_clear()
            else:
                self.prev_point = pos
            self.repaint()
            return

        # 多边形/顶点移动逻辑（扩展支持多边形）
        if Qt.LeftButton & ev.buttons():
            if self.selected_vertex():
                self.bounded_move_vertex(pos)  # 复用顶点移动逻辑
                self.shapeMoved.emit()
                self.repaint()
            elif self.selected_shape and self.prev_point:
                self.override_cursor(CURSOR_MOVE)
                self.bounded_move_shape(self.selected_shape, pos)  # 复用形状移动逻辑
                self.shapeMoved.emit()
                self.repaint()
            else:
                # 平移逻辑（保持不变）
                delta = ev.pos() - self.pan_initial_pos
                self.scrollRequest.emit(delta.x(), Qt.Horizontal)
                self.scrollRequest.emit(delta.y(), Qt.Vertical)
                self.update()
            return

        # 悬停高亮逻辑（支持多边形顶点）
        self.setToolTip("Image")
        priority_list = self.shapes + ([self.selected_shape] if self.selected_shape else [])
        for shape in reversed([s for s in priority_list if self.isVisible(s)]):
            index = shape.nearest_vertex(pos, self.epsilon)
            if index is not None:
                if self.selected_vertex():
                    self.h_shape.highlight_clear()
                self.h_vertex, self.h_shape = index, shape
                shape.highlight_vertex(index, shape.MOVE_VERTEX)
                self.override_cursor(CURSOR_POINT)
                self.setToolTip("Click & drag to move point")
                self.update()
                break
            elif shape.contains_point(pos):
                if self.selected_vertex():
                    self.h_shape.highlight_clear()
                self.h_vertex, self.h_shape = None, shape
                self.setToolTip(f"Click & drag to move shape '{shape.label}'")
                self.override_cursor(CURSOR_GRAB)
                self.update()
                break
        else:
            if self.h_shape:
                self.h_shape.highlight_clear()
                self.update()
            self.h_vertex, self.h_shape = None, None
            self.override_cursor(CURSOR_DEFAULT)

    def mousePressEvent(self, ev):
        pos = self.transform_pos(ev.pos())

        if ev.button() == Qt.LeftButton:
            if self.drawing():
                self.handle_drawing(pos)
            else:
                selection = self.select_shape_point(pos)
                self.prev_point = pos

                if selection is None:
                    # pan
                    QApplication.setOverrideCursor(QCursor(Qt.OpenHandCursor))
                    self.pan_initial_pos = ev.pos()

        elif ev.button() == Qt.RightButton and self.editing():
            self.select_shape_point(pos)
            self.prev_point = pos
        self.update()

    def mouseReleaseEvent(self, ev):
        pos = self.transform_pos(ev.pos())
        if ev.button() == Qt.RightButton:
            # 多边形模式下右键闭合形状
            if self.drawing() and self.drawing_mode == POLYGON and self.current:
                self.finalise()
                self.drawingPolygon.emit(False)
                return
            # 原有右键菜单逻辑
            menu = self.menus[bool(self.selected_shape_copy)]
            self.restore_cursor()
            if not menu.exec_(self.mapToGlobal(ev.pos())) and self.selected_shape_copy:
                self.selected_shape_copy = None
                self.repaint()
        elif ev.button() == Qt.LeftButton and self.selected_shape:
            if self.selected_vertex():
                self.override_cursor(CURSOR_POINT)
            else:
                self.override_cursor(CURSOR_GRAB)
        elif ev.button() == Qt.LeftButton:
            if self.drawing():
                self.handle_drawing(pos)
            else:
                QApplication.restoreOverrideCursor()

    def end_move(self, copy=False):
        assert self.selected_shape and self.selected_shape_copy
        shape = self.selected_shape_copy
        # del shape.fill_color
        # del shape.line_color
        if copy:
            self.shapes.append(shape)
            self.selected_shape.selected = False
            self.selected_shape = shape
            self.repaint()
        else:
            self.selected_shape.points = [p for p in shape.points]
        self.selected_shape_copy = None

    def hide_background_shapes(self, value):
        self.hide_background = value
        if self.selected_shape:
            # Only hide other shapes if there is a current selection.
            # Otherwise the user will not be able to select a shape.
            self.set_hiding(True)
            self.repaint()

    def handle_drawing(self, pos):
        if self.drawing_mode == RECTANGLE:
            self._handle_rect_drawing(pos)
        elif self.drawing_mode == POLYGON:
            self._handle_polygon_drawing(pos)

    def _handle_rect_drawing(self, pos):
        if self.current and not self.current.reach_max_points():
            init_pos = self.current[0]
            min_x = init_pos.x()
            min_y = init_pos.y()
            target_pos = self.line[1]
            max_x = target_pos.x()
            max_y = target_pos.y()
            self.current.add_point(QPointF(max_x, min_y))
            self.current.add_point(target_pos)
            self.current.add_point(QPointF(min_x, max_y))
            self.finalise()
        elif not self.out_of_pixmap(pos):
            self.current = Shape()
            self.current.add_point(pos)
            self.line.points = [pos, pos]
            self.set_hiding()
            self.drawingPolygon.emit(True)
            self.update()

    def _handle_polygon_drawing(self, pos):
        if not self.out_of_pixmap(pos):
            # 首次点击：创建新多边形
            if self.current is None:
                self.current = PolygonShape(line_color=self.drawing_line_color)
                self.current.add_point(pos)
                self.line.points = [pos, pos]
                self.set_hiding()
                self.drawingPolygon.emit(True)
            else:
                # 后续点击：添加顶点（避免重复点）
                last_point = self.current.points[-1]
                if distance(pos - last_point) > 5:  # 距离大于5像素才添加
                    self.current.add_point(pos)
                    if len(self.current.points) > 2 and self.close_enough(pos, self.current.points[0]):
                        self.current.highlight_vertex(0, Shape.NEAR_VERTEX)
            self.update()

    def set_hiding(self, enable=True):
        self._hide_background = self.hide_background if enable else False

    def can_close_shape(self):
        if self.drawing_mode == RECTANGLE:
            return self.drawing() and self.current and len(self.current) > 2
        elif self.drawing_mode == POLYGON:
            return self.drawing() and self.current and len(self.current.points) >= 3
        return None

    def mouseDoubleClickEvent(self, ev):
        if self.can_close_shape():
            if self.drawing_mode == RECTANGLE and len(self.current) > 3:
                self.current.pop_point()
            self.finalise()

    def select_shape(self, shape):
        self.de_select_shape()
        shape.selected = True
        self.selected_shape = shape
        self.set_hiding()
        self.selectionChanged.emit(True)
        self.update()

    def select_shape_point(self, point):
        """Select the first shape created which contains this point."""
        self.de_select_shape()
        if self.selected_vertex():  # A vertex is marked for selection.
            index, shape = self.h_vertex, self.h_shape
            shape.highlight_vertex(index, shape.MOVE_VERTEX)
            self.select_shape(shape)
            return self.h_vertex
        for shape in reversed(self.shapes):
            if self.isVisible(shape) and shape.contains_point(point):
                self.select_shape(shape)
                self.calculate_offsets(shape, point)
                return self.selected_shape
        return None

    def calculate_offsets(self, shape, point):
        rect = shape.bounding_rect()
        x1 = rect.x() - point.x()
        y1 = rect.y() - point.y()
        x2 = (rect.x() + rect.width()) - point.x()
        y2 = (rect.y() + rect.height()) - point.y()
        self.offsets = QPointF(x1, y1), QPointF(x2, y2)

    def snap_point_to_canvas(self, x, y):
        """
        Moves a point x,y to within the boundaries of the canvas.
        :return: (x,y,snapped) where snapped is True if x or y were changed, False if not.
        """
        if x < 0 or x > self.pixmap.width() or y < 0 or y > self.pixmap.height():
            x = max(x, 0)
            y = max(y, 0)
            x = min(x, self.pixmap.width())
            y = min(y, self.pixmap.height())
            return x, y, True

        return x, y, False

    def bounded_move_vertex(self, pos):
        index, shape = self.h_vertex, self.h_shape
        point = shape[index]
        if self.out_of_pixmap(pos):
            size = self.pixmap.size()
            clipped_x = min(max(0, pos.x()), size.width())
            clipped_y = min(max(0, pos.y()), size.height())
            pos = QPointF(clipped_x, clipped_y)

        # 仅矩形支持正方形联动，多边形直接移动当前顶点
        if self.draw_square and isinstance(shape, Shape) and not isinstance(shape, PolygonShape):
            opposite_point_index = (index + 2) % 4
            opposite_point = shape[opposite_point_index]

            min_size = min(abs(pos.x() - opposite_point.x()), abs(pos.y() - opposite_point.y()))
            direction_x = -1 if pos.x() - opposite_point.x() < 0 else 1
            direction_y = -1 if pos.y() - opposite_point.y() < 0 else 1
            shift_pos = QPointF(opposite_point.x() + direction_x * min_size - point.x(),
                                opposite_point.y() + direction_y * min_size - point.y())
        else:
            shift_pos = pos - point

        shape.move_vertex_by(index, shift_pos)

        if not isinstance(shape, PolygonShape):
            left_index = (index + 1) % 4
            right_index = (index + 3) % 4
            if index % 2 == 0:
                right_shift = QPointF(shift_pos.x(), 0)
                left_shift = QPointF(0, shift_pos.y())
            else:
                left_shift = QPointF(shift_pos.x(), 0)
                right_shift = QPointF(0, shift_pos.y())
            shape.move_vertex_by(right_index, right_shift)
            shape.move_vertex_by(left_index, left_shift)

    def bounded_move_shape(self, shape, pos):
        if self.out_of_pixmap(pos):
            return False  # No need to move
        o1 = pos + self.offsets[0]
        if self.out_of_pixmap(o1):
            pos -= QPointF(min(0, o1.x()), min(0, o1.y()))
        o2 = pos + self.offsets[1]
        if self.out_of_pixmap(o2):
            pos += QPointF(min(0, self.pixmap.width() - o2.x()),
                           min(0, self.pixmap.height() - o2.y()))
        # The next line tracks the new position of the cursor
        # relative to the shape, but also results in making it
        # a bit "shaky" when nearing the border and allows it to
        # go outside of the shape's area for some reason. XXX
        # self.calculateOffsets(self.selectedShape, pos)
        dp = pos - self.prev_point
        if dp:
            shape.move_by(dp)
            self.prev_point = pos
            return True
        return False

    def de_select_shape(self):
        if self.selected_shape:
            self.selected_shape.selected = False
            self.selected_shape = None
            self.set_hiding(False)
            self.selectionChanged.emit(False)
            self.update()

    def delete_selected(self):
        if self.selected_shape:
            shape = self.selected_shape
            self.un_highlight(shape)
            self.shapes.remove(self.selected_shape)
            self.selected_shape = None
            self.update()
            return shape

    def copy_selected_shape(self):
        if self.selected_shape:
            shape = self.selected_shape.copy()
            self.de_select_shape()
            self.shapes.append(shape)
            shape.selected = True
            self.selected_shape = shape
            self.bounded_shift_shape(shape)
            return shape

    def bounded_shift_shape(self, shape):
        # Try to move in one direction, and if it fails in another.
        # Give up if both fail.
        point = shape[0]
        offset = QPointF(2.0, 2.0)
        self.calculate_offsets(shape, point)
        self.prev_point = point
        if not self.bounded_move_shape(shape, point - offset):
            self.bounded_move_shape(shape, point + offset)

    def paintEvent(self, event):
        if not self.pixmap:
            return super().paintEvent(event)

        # 初始化画家并配置渲染参数
        p = self._painter
        p.begin(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.TextAntialiasing)

        # 应用缩放和偏移偏移（将图像坐标映射到窗口坐标）
        p.scale(self.scale, self.scale)
        p.translate(self.offset_to_center())

        # 绘制原始图像（优化：直接在原图像上叠加，避免创建临时QPixmap）
        p.drawPixmap(0, 0, self.pixmap)

        # 绘制叠加层（如亮度/对比度调整）
        if self.overlay_color.alpha() > 0:
            p.save()  # 保存当前画家状态
            p.setCompositionMode(QPainter.CompositionMode_Overlay)
            p.fillRect(self.pixmap.rect(), self.overlay_color)
            p.restore()  # 恢复状态，避免影响后续绘制

        # 配置形状绘制参数（缩放适配）
        Shape.scale = self.scale
        Shape.label_font_size = self.label_font_size

        # 绘制已保存的形状（矩形/多边形）
        for shape in self.shapes:
            # 仅显示选中的形状或未隐藏的背景形状
            if (shape.selected or not self._hide_background) and self.isVisible(shape):
                # 选中或悬停的形状启用填充
                shape.fill = shape.selected or shape == self.h_shape
                shape.paint(p)

        # 绘制当前正在编辑的形状（未完成的矩形/多边形）
        if self.current:
            self.current.paint(p)
            self.line.paint(p)  # 辅助线（当前顶点到鼠标的连线）

        # 绘制复制的形状（拖拽复制时的预览）
        if self.selected_shape_copy:
            self.selected_shape_copy.paint(p)

        # 矩形模式：绘制临时矩形框（虚线网格）
        if self.current and self.drawing_mode == RECTANGLE and len(self.line) == 2:
            left_top = self.line[0]
            right_bottom = self.line[1]
            rect_width = right_bottom.x() - left_top.x()
            rect_height = right_bottom.y() - left_top.y()

            # 配置矩形画笔（虚线+半透明）
            rect_pen = QPen(self.drawing_rect_color)
            rect_pen.setStyle(Qt.DashLine)
            rect_pen.setWidth(1)
            p.setPen(rect_pen)

            # 配置填充（网格图案）
            brush = QBrush(Qt.BDiagPattern)
            brush.setColor(QColor(self.drawing_rect_color.red(),
                                  self.drawing_rect_color.green(),
                                  self.drawing_rect_color.blue(), 64))  # 半透明
            p.setBrush(brush)

            # 绘制矩形
            p.drawRect(int(left_top.x()), int(left_top.y()),
                       int(rect_width), int(rect_height))

        # 绘制辅助线（当前鼠标位置的十字线）
        if self.drawing() and not self.prev_point.isNull() and not self.out_of_pixmap(self.prev_point):
            cross_pen = QPen(QColor(0, 0, 0, 128))  # 半透明黑色
            cross_pen.setStyle(Qt.DotLine)
            p.setPen(cross_pen)
            # 竖线
            p.drawLine(int(self.prev_point.x()), 0,
                       int(self.prev_point.x()), int(self.pixmap.height()))
            # 横线
            p.drawLine(0, int(self.prev_point.y()),
                       int(self.pixmap.width()), int(self.prev_point.y()))

        # 设置背景色（验证状态反馈）
        self.setAutoFillBackground(True)
        if self.verified:
            pal = self.palette()
            pal.setColor(self.backgroundRole(), QColor(184, 239, 38, 128))  # 浅绿（已验证）
            self.setPalette(pal)
        else:
            pal = self.palette()
            pal.setColor(self.backgroundRole(), QColor(232, 232, 232, 255))  # 浅灰（未验证）
            self.setPalette(pal)

        p.end()

    def transform_pos(self, point):
        """将窗口坐标转换为图像坐标"""
        # 分解运算步骤，避免直接使用组合运算符
        scaled_point = QPointF(
            point.x() / self.scale,
            point.y() / self.scale
        )
        offset = self.offset_to_center()
        result = QPointF(
            scaled_point.x() - offset.x(),
            scaled_point.y() - offset.y()
        )
        return result

    def offset_to_center(self):
        """计算中心偏移量"""
        if not self.pixmap:
            return QPointF(0, 0)

        center = self.rect().center()
        return QPointF(
            center.x() / self.scale - self.pixmap.width() / 2.0,
            center.y() / self.scale - self.pixmap.height() / 2.0
        )

    def out_of_pixmap(self, p):
        w, h = self.pixmap.width(), self.pixmap.height()
        return not (0 <= p.x() <= w and 0 <= p.y() <= h)

    def finalise(self):
        assert self.current
        if self.drawing_mode == POLYGON:
            # 多边形需要至少3个顶点才能闭合
            if len(self.current.points) < 3:
                self.current = None
                self.drawingPolygon.emit(False)
                self.update()
                return
            # 闭合多边形（连接最后一个点到起点）
            self.current.close()
        # 通用逻辑：添加到形状列表
        self.shapes.append(self.current)
        self.current = None
        self.set_hiding(False)
        self.newShape.emit()
        self.update()

    def close_enough(self, p1, p2):
        # d = distance(p1 - p2)
        # m = (p1-p2).manhattanLength()
        # print "d %.2f, m %d, %.2f" % (d, m, d - m)
        return distance(p1 - p2) < self.epsilon

    # These two, along with a call to adjustSize are required for the
    # scroll area.
    def sizeHint(self):
        return self.minimumSizeHint()

    def minimumSizeHint(self):
        if self.pixmap:
            return self.scale * self.pixmap.size()
        return super(Canvas, self).minimumSizeHint()

    def wheelEvent(self, ev):
        qt_version = 4 if hasattr(ev, "delta") else 5
        if qt_version == 4:
            if ev.orientation() == Qt.Vertical:
                v_delta = ev.delta()
                h_delta = 0
            else:
                h_delta = ev.delta()
                v_delta = 0
        else:
            delta = ev.angleDelta()
            h_delta = delta.x()
            v_delta = delta.y()

        mods = ev.modifiers()
        # 修正：使用 & 运算符判断修饰键组合，无需转换为 int
        if (mods & (Qt.ControlModifier | Qt.ShiftModifier)) == (Qt.ControlModifier | Qt.ShiftModifier) and v_delta:
            self.lightRequest.emit(v_delta)
        elif (mods & Qt.ControlModifier) == Qt.ControlModifier and v_delta:
            self.zoomRequest.emit(v_delta)
        else:
            v_delta and self.scrollRequest.emit(v_delta, Qt.Vertical)
            h_delta and self.scrollRequest.emit(h_delta, Qt.Horizontal)
        ev.accept()

    def keyPressEvent(self, ev):
        key = ev.key()
        if key == Qt.Key_Escape and self.current:
            # 多边形模式下：撤销最后一个顶点
            if self.drawing_mode == POLYGON and len(self.current.points) > 1:
                self.current.pop_point()
                self.update()
            else:
                # 矩形模式：直接取消
                self.current = None
                self.drawingPolygon.emit(False)
                self.update()
        elif key == Qt.Key_Return and self.can_close_shape():
            self.finalise()  # 回车闭合多边形
        elif key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.selected_shape:
            self.move_one_pixel({
                                    Qt.Key_Left: 'Left',
                                    Qt.Key_Right: 'Right',
                                    Qt.Key_Up: 'Up',
                                    Qt.Key_Down: 'Down'
                                }[key])

    def move_one_pixel(self, direction):
        step = QPointF(0, 0)
        if direction == 'Left':
            step = QPointF(-1.0, 0)
        elif direction == 'Right':
            step = QPointF(1.0, 0)
        elif direction == 'Up':
            step = QPointF(0, -1.0)
        elif direction == 'Down':
            step = QPointF(0, 1.0)

        if not self.move_out_of_bound(step):
            for i in range(len(self.selected_shape.points)):
                self.selected_shape.points[i] += step
            self.shapeMoved.emit()
            self.repaint()

    def move_out_of_bound(self, step):
        points = [p + step for p in self.selected_shape.points]
        return any(self.out_of_pixmap(p) for p in points)

    def set_last_label(self, text, line_color=None, fill_color=None):
        assert text
        self.shapes[-1].label = text
        if line_color:
            self.shapes[-1].line_color = line_color

        if fill_color:
            self.shapes[-1].fill_color = fill_color

        return self.shapes[-1]

    def undo_last_line(self):
        assert self.shapes
        self.current = self.shapes.pop()
        self.current.set_open()
        self.line.points = [self.current[-1], self.current[0]]
        self.drawingPolygon.emit(True)

    def reset_all_lines(self):
        assert self.shapes
        self.current = self.shapes.pop()
        self.current.set_open()
        self.line.points = [self.current[-1], self.current[0]]
        self.drawingPolygon.emit(True)
        self.current = None
        self.drawingPolygon.emit(False)
        self.update()

    def load_pixmap(self, pixmap):
        self.pixmap = pixmap
        self.shapes = []
        self.scale = 1.0
        self.updateGeometry()
        self.repaint()

    def load_shapes(self, shapes):
        self.shapes = list(shapes)
        self.current = None
        self.repaint()

    def set_shape_visible(self, shape, value):
        self.visible[shape] = value
        self.repaint()

    def current_cursor(self):
        cursor = QApplication.overrideCursor()
        if cursor is not None:
            cursor = cursor.shape()
        return cursor

    def override_cursor(self, cursor):
        self._cursor = cursor
        if self.current_cursor() is None:
            QApplication.setOverrideCursor(cursor)
        else:
            QApplication.changeOverrideCursor(cursor)

    def restore_cursor(self):
        QApplication.restoreOverrideCursor()

    def reset_state(self):
        self.de_select_shape()
        self.un_highlight()
        self.selected_shape_copy = None

        self.restore_cursor()
        self.pixmap = None
        self.update()

    def set_drawing_shape_to_square(self, status):
        self.draw_square = status
