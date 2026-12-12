import sys, os, tempfile, traceback
from pathlib import Path
import pymupdf as pdf
from PySide6.QtWidgets import *
from PySide6.QtGui import *
from PySide6.QtCore import *
import qtawesome as qa
pdf.TOOLS.set_small_glyph_heights(True)
def icon(name,c='#353a44'): return qa.icon('mdi6.'+name,color=c)
def render(p,z):
    if p.rect.get_area()*z*z>30000000: raise ValueError('Уменьшите масштаб страницы')
    m=p.get_pixmap(matrix=pdf.Matrix(z,z))
    return QPixmap.fromImage(QImage(m.samples,m.width,m.height,m.stride,QImage.Format_RGB888))
def replace(p,s,t):
    r=pdf.Rect(s['bbox'])
    font='C:/Windows/Fonts/arial'+('bd' if s['flags']&16 else '')+'.ttf'
    size=s['size']
    if t:
        width=pdf.Font(fontfile=font).text_length(t,fontsize=size)
        if width>r.width: size*=r.width/width
        if size<s['size']*.65: raise ValueError('Строка слишком длинная. Сократите текст.')
    r.y0+=r.height*.28
    r.y1-=r.height*.28
    p.add_redact_annot(r,fill=False,cross_out=False)
    p.apply_redactions(images=0,graphics=0)
    if t:p.insert_text(s['origin'],t,fontfile=font,fontname='LocalArial'+str(s['flags']),fontsize=size,color=pdf.sRGB_to_pdf(s['color']))
class Sheet(QLabel):
    def mousePressEvent(self,e):
        self.start=e.pos()
        self.points=[e.pos()]
    def mouseMoveEvent(self,e):
        if e.buttons() and hasattr(self,'points'):
            self.points.append(e.pos());self.update()
    def mouseReleaseEvent(self,e):
        if not hasattr(self,'points'):return
        pts=self.points
        del self.points
        self.update()
        w.edit(self.start,e.pos(),pts+[e.pos()])
    def paintEvent(self,e):
        super().paintEvent(e)
        q=QPainter(self)
        q.scale(w.z,w.z)
        for r in w.hits:q.fillRect(QRectF(*r.tl,r.width,r.height),QColor(255,165,0,110))
        if w.mode==1:
            q.setPen(QPen(QColor('#90bafa'),.6))
            for s in w.spans:
                r=pdf.Rect(s['bbox'])*w.page.rotation_matrix
                q.drawRect(QRectF(r.x0,r.y0,r.width,r.height))
        q.resetTransform()
        if hasattr(self,'points'):
            q.setPen(QPen(QColor('#1765da'),2))
            if w.mode==4:q.drawPolyline(QPolygon(self.points))
            else:q.drawRect(QRect(self.start,self.points[-1]).normalized())
class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1240,850);self.setAcceptDrops(True)
        self.setWindowIcon(icon('file-pdf-box','#dc3037'))
        self.doc=None;self.mode=0;self.z=1;self.hits=[];self.spans=[]
        self.setWindowTitle('Лист PDF')
        self.setStyleSheet("""
        QWidget{font:10pt 'Segoe UI';color:#252931;background:white}
        QToolBar{border:0;border-bottom:1px solid #ddd;padding:7px;spacing:4px}
        QPushButton,QToolButton{border:0;border-radius:6px;padding:8px}
        QPushButton:hover,QToolButton:hover{background:#edf1f6}
        QPushButton:checked,QToolButton:checked{background:#deebff;color:#095bc6}
        QPushButton#blue{background:#1466dc;color:white;font-weight:600;padding:9px 18px;border-radius:16px}
        QLineEdit,QSpinBox{padding:5px;border:1px solid #ccd1d8;border-radius:5px}
        QListWidget{border:0;background:#f7f8fa;outline:0}
        QListWidget::item{padding:7px;border-radius:6px}
        QListWidget::item:selected{background:#dbeaff;color:#1253af}
        QScrollArea{border:0} QScrollBar{background:#eee}
        QStatusBar{border-top:1px solid #ddd}
        """)
        bar=self.addToolBar('Файл');bar.setMovable(False)
        def button(i,t,fn,key='',blue=False):
            b=QPushButton(icon(i,'white' if blue else '#343943'),t)
            b.clicked.connect(lambda:fn())
            if key:b.setShortcut(key)
            if blue:b.setObjectName('blue')
            bar.addWidget(b);return b
        button('folder-open-outline','Открыть',self.open,'Ctrl+O')
        button('content-save-outline','Сохранить',self.save,'Ctrl+S',True)
        button('content-save-edit-outline','Сохранить как…',self.save_as,'Ctrl+Shift+S').setToolTip('Сохранить под другим именем (Ctrl+Shift+S)')
        bar.addSeparator()
        button('undo','',lambda:self.history(-1),'Ctrl+Z').setToolTip('Отменить')
        button('redo','',lambda:self.history(1),'Ctrl+Y').setToolTip('Повторить')
        self.search=QLineEdit();self.search.setPlaceholderText('Найти в PDF');self.search.setMaximumWidth(210)
        bar.addWidget(self.search);self.search.returnPressed.connect(self.find)
        button('magnify','',self.find)
        QShortcut(QKeySequence('Ctrl+F'),self,activated=self.search.setFocus)
        bar.addSeparator()
        button('chevron-left','',lambda:self.go(self.n-1),'PgUp')
        self.num=QSpinBox();self.num.setMinimum(1);self.num.valueChanged.connect(lambda i:self.go(i-1));bar.addWidget(self.num)
        self.total=QLabel(' / — ');bar.addWidget(self.total)
        button('chevron-right','',lambda:self.go(self.n+1),'PgDown')
        button('minus','',lambda:self.zoom(self.z/1.2),'Ctrl+-')
        self.percent=QLabel('100%');bar.addWidget(self.percent)
        button('plus','',lambda:self.zoom(self.z*1.2),'Ctrl++')
        button('arrow-expand-horizontal','',self.fit).setToolTip('По ширине')
        root=QWidget();self.setCentralWidget(root);row=QHBoxLayout(root);row.setContentsMargins(0,0,0,0);row.setSpacing(0)
        side=QWidget();side.setFixedWidth(222);row.addWidget(side);col=QVBoxLayout(side);col.setSpacing(3)
        col.addWidget(QLabel('  <h3>Инструменты</h3>'))
        self.group=QButtonGroup(self)
        for i,(ic,t) in enumerate(zip('cursor-default-outline text-box-edit-outline format-text marker pencil-outline rectangle-outline image-outline comment-text-outline'.split(),'Просмотр|Изменить текст|Добавить текст|Выделить|Перо и подпись|Белая заливка|Изображение|Комментарий'.split('|'))):
            b=QPushButton(icon(ic,'#1961bc'),t);b.setStyleSheet('text-align:left;padding:10px');b.setIconSize(QSize(21,21));b.setCheckable(True);self.group.addButton(b,i);col.addWidget(b)
        self.group.button(0).setChecked(True);self.group.idClicked.connect(self.choose)
        self.size=QSpinBox();self.size.setRange(5,120);self.size.setValue(13);self.size.setPrefix('Текст   ');self.size.setSuffix(' пт');col.addWidget(self.size)
        self.color=QColor('#172538');self.cb=QPushButton(icon('circle','#172538'),'Цвет текста и пера');self.cb.clicked.connect(self.pick);col.addWidget(self.cb)
        col.addStretch();col.addWidget(QLabel('<h3>Страницы</h3>'))
        for i,t,f in [('rotate-right','Повернуть',lambda:self.change(lambda p:p.set_rotation((p.rotation+90)%360))),('file-plus-outline','Вставить PDF',self.merge),('trash-can-outline','Удалить страницу',self.remove)]:
            b=QPushButton(icon(i),t);b.setStyleSheet('text-align:left');b.clicked.connect(f);col.addWidget(b)
        self.area=QScrollArea();self.area.setAlignment(Qt.AlignCenter);self.area.viewport().setStyleSheet('background:#e6e8ec');row.addWidget(self.area,1)
        self.sheet=Sheet();self.area.setWidget(self.sheet);self.sheet.hide()
        self.welcome=QWidget();l=QVBoxLayout(self.welcome);l.setAlignment(Qt.AlignCenter)
        logo=QLabel();logo.setPixmap(icon('file-pdf-box','#d83242').pixmap(78,78));logo.setAlignment(Qt.AlignCenter);l.addWidget(logo)
        l.addWidget(QLabel('<center><h1>Лист PDF</h1>Перетащите документ в окно<br>или выберите файл на компьютере<br></center>'))
        b=QPushButton('Открыть PDF');b.setObjectName('blue');b.clicked.connect(lambda:self.open());l.addWidget(b)
        row.addWidget(self.welcome,1);self.area.hide()
        self.pages=QListWidget();self.pages.setFixedWidth(152);self.pages.setIconSize(QSize(106,140));self.pages.setViewMode(QListView.IconMode);self.pages.setMovement(QListView.Static);self.pages.setSpacing(5);self.pages.currentRowChanged.connect(self.go);row.addWidget(self.pages);self.pages.hide()
        self.n=0;self.statusBar().showMessage('Лист PDF    •    Работа на компьютере без загрузки в интернет')
    @property
    def page(self):return self.doc[self.n]
    def choose(self,i):
        self.mode=i;self.sheet.update();self.sheet.setCursor(Qt.ArrowCursor if not i else Qt.CrossCursor)
        self.statusBar().showMessage(['Листайте страницы клавишами PgUp и PgDown','Нажмите на текст в голубой рамке. Для скана используйте заливку и добавление текста.','Щёлкните там, где начнётся строка','Обведите область мышью','Рисуйте мышью','Обведите область. Заливка только скрывает содержимое.','Выделите место для изображения','Щёлкните на странице для заметки'][i])
    def pick(self):
        c=QColorDialog.getColor(self.color,self)
        if c.isValid():self.color=c;self.cb.setIcon(icon('circle',c.name()))
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls():e.acceptProposedAction()
    def dropEvent(self,e):self.open(e.mimeData().urls()[0].toLocalFile())
    def confirm(self):
        if not self.doc or self.snap[self.idx] is self.saved:return True
        m=QMessageBox;q=m.question(self,'Лист PDF','Сохранить изменения?',m.Save|m.Discard|m.Cancel)
        return q==m.Discard or (q==m.Save and self.save())
    def closeEvent(self,e):
        if not self.confirm():e.ignore()
    def open(self,path=None):
        if not self.confirm():return
        path=path or QFileDialog.getOpenFileName(self,'Открыть','','PDF (*.pdf)')[0]
        if not path:return
        d=pdf.open(stream=Path(path).read_bytes(),filetype="pdf")
        if not d.is_pdf or not len(d) or d.needs_pass:raise ValueError('Нужен PDF без пароля с доступными страницами')
        data=d.tobytes();render(d[0],.2)
        self.owned=False;self.path=path;self.doc=d;self.snap=[data];self.saved=data;self.idx=self.n=0
        self.area.show();self.sheet.show();self.pages.show();self.welcome.hide()
        self.search.clear();self.refresh();QTimer.singleShot(0,self.fit)
    def refresh(self):
        self.setWindowTitle(('* ' if self.saved is not self.snap[self.idx] else '')+Path(self.path).name+'   —   Лист PDF')
        self.pages.blockSignals(True);self.pages.clear()
        for i in range(len(self.doc)):
            item=QListWidgetItem(str(i+1));item.setSizeHint(QSize(124,168));self.pages.addItem(item)
        self.pages.blockSignals(False);self.num.blockSignals(True);self.num.setMaximum(len(self.doc));self.num.blockSignals(False)
        self.total.setText(' / '+str(len(self.doc)));self.go(min(self.n,len(self.doc)-1))
    def go(self,n):
        if not self.doc or not 0<=n<len(self.doc):return
        self.n=n;self.num.blockSignals(True);self.num.setValue(n+1);self.num.blockSignals(False)
        self.pages.blockSignals(True);self.pages.setCurrentRow(n);self.pages.blockSignals(False)
        for i in range(max(0,n-6),min(len(self.doc),n+7)):
            item=self.pages.item(i)
            if item.icon().isNull():
                p=self.doc[i];item.setIcon(QIcon(render(p,min(105/p.rect.width,139/p.rect.height))))
        self.zoom(self.z);self.area.verticalScrollBar().setValue(0)
    def fit(self):
        if self.doc:self.zoom((self.area.width()-48)/self.page.rect.width)
    def zoom(self,z):
        if not self.doc:return
        p=self.page;self.z=min(5,max(.05,z),(29000000/p.rect.get_area())**.5)
        pix=render(p,self.z);self.sheet.setPixmap(pix);self.sheet.setFixedSize(pix.size());self.percent.setText(f'{self.z*100:.0f}%')
        self.spans=[s for b in p.get_text('dict',flags=0)['blocks'] for l in b.get('lines',[]) if l['dir']==(1.,0.) for s in l['spans'] if s['text'].strip()]
        self.hits=[r*p.rotation_matrix for r in p.search_for(self.search.text())] if self.search.text() else []
        self.sheet.update()
    def find(self):
        if not self.doc or not self.search.text():return
        for i in range(len(self.doc)):
            n=(self.n+i+int(bool(self.hits) and getattr(self,'last','')==self.search.text()))%len(self.doc)
            if self.doc[n].search_for(self.search.text()):
                self.last=self.search.text();self.go(n);self.area.ensureVisible(int(self.hits[0].x0*self.z),int(self.hits[0].y0*self.z));return
        self.zoom(self.z);self.statusBar().showMessage('Ничего не найдено')
    def change(self,fn):
        if not self.doc:return
        try:
            fn(self.page);data=self.doc.tobytes(garbage=3,deflate=True)
        except Exception:
            self.doc=pdf.open(stream=self.snap[self.idx],filetype='pdf');raise
        self.snap=self.snap[:self.idx+1]+[data]
        while len(self.snap)>2 and (len(self.snap)>31 or sum(map(len,self.snap))>300000000):self.snap.pop(0)
        self.idx=len(self.snap)-1;self.doc=pdf.open(stream=data,filetype='pdf')
        y=self.area.verticalScrollBar();v=y.value();self.refresh();y.setValue(v)
    def history(self,d):
        if self.doc and 0<=self.idx+d<len(self.snap):
            self.idx+=d;self.doc=pdf.open(stream=self.snap[self.idx],filetype='pdf');self.refresh()
    def remove(self):
        if self.doc and len(self.doc)>1 and QMessageBox.question(self,'Страница',f'Удалить страницу {self.n+1}?')==QMessageBox.Yes:self.change(lambda p:self.doc.delete_page(self.n))
    def merge(self):
        if self.doc:
            path=QFileDialog.getOpenFileName(self,'Вставить после текущей страницы','','PDF (*.pdf)')[0]
            if path:
                with pdf.open(path) as d:self.change(lambda p:self.doc.insert_pdf(d,start_at=self.n+1))
    def save_as(self):
        return self.save(True)
    def save(self,copy=False):
        if not self.doc:return False
        path=self.path
        if copy or not getattr(self,'owned',False) or getattr(self,'target','')!=path:
            dialog=QFileDialog(self,'Сохранить как',str(Path(path).parent),'PDF (*.pdf)')
            dialog.setAcceptMode(QFileDialog.AcceptSave)
            dialog.setDefaultSuffix('pdf')
            dialog.selectFile(Path(path).stem+(' — копия' if copy else ' — правки')+'.pdf')
            if not dialog.exec():return False
            path=dialog.selectedFiles()[0]
            if not path.lower().endswith('.pdf'):
                raise ValueError('Укажите имя файла с расширением .pdf')
        if not path:return False
        with tempfile.NamedTemporaryFile(dir=Path(path).parent,delete=False) as f:
            f.write(self.snap[self.idx])
        try:
            with pdf.open(f.name,filetype='pdf') as d:
                if len(d)!=len(self.doc):raise ValueError('Ошибка проверки PDF')
            os.replace(f.name,path)
        finally:Path(f.name).unlink(missing_ok=True)
        self.path=self.target=path;self.owned=True;self.saved=self.snap[self.idx];self.refresh();self.statusBar().showMessage('Сохранено   '+path);return True
    def edit(self,a,b,pts):
        m=self.mode
        if not m:return
        matrix=self.page.derotation_matrix
        def point(x):return pdf.Point(x.x()/self.z,x.y()/self.z)*matrix
        x=point(a);r=pdf.Rect(x,point(b)).normalize();c=self.color.getRgbF()[:3]
        if m==1:
            for s in self.spans:
                if x in pdf.Rect(s['bbox']):
                    t,ok=QInputDialog.getText(self,'Изменить текст','Новый текст (пустая строка удалит фрагмент)',text=s['text'])
                    if ok and t!=s['text']:self.change(lambda p:replace(p,s,t))
                    return
            self.statusBar().showMessage('Здесь нет горизонтального текста. Для сканов используйте белую заливку и новый текст.')
        elif m in (2,7):
            t,ok=QInputDialog.getMultiLineText(self,'Лист PDF','Введите текст')
            if ok and t:
                def add(p):
                    if m==7:p.add_text_annot(x,t)
                    elif p.insert_text(x,t,fontname='LocalArial',fontfile='C:/Windows/Fonts/arial.ttf',fontsize=self.size.value(),color=c,rotate=p.rotation)<len(t.splitlines()):raise ValueError('Текст не помещается')
                self.change(add)
        elif m==4:self.change(lambda p:p.draw_polyline([point(i) for i in pts],color=c,width=1.6,lineCap=1,lineJoin=1))
        elif min(r.width,r.height)<2:self.statusBar().showMessage('Зажмите кнопку мыши и выделите прямоугольник')
        elif m==3:self.change(lambda p:p.draw_rect(r,color=None,fill=(1,.83,0),fill_opacity=.34))
        elif m==5:self.change(lambda p:p.draw_rect(r,color=None,fill=(1,1,1)))
        elif m==6:
            path=QFileDialog.getOpenFileName(self,'Изображение','','PNG, JPEG (*.png *.jpg *.jpeg)')[0]
            if path:self.change(lambda p:p.insert_image(r,filename=path,rotate=p.rotation))
if __name__=='__main__':
    app=QApplication(sys.argv);app.setStyle('Fusion')
    def error(t,v,tb):
        traceback.print_exception(t,v,tb);QMessageBox.warning(None,'Лист PDF',str(v))
    sys.excepthook=error
    w=Window();w.show()
    if len(sys.argv)>1:w.open(sys.argv[1])
    sys.exit(app.exec())

