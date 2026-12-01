from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout


class OfficialSourceDialog(QDialog):
    """区分系统打开请求与网页实际呈现，始终保留官方地址备用。"""
    def __init__(self, url, requested, parent):
        super().__init__(parent)
        self.setWindowTitle("官方标准页面")
        self.resize(620, 150)
        layout = QVBoxLayout(self)
        self.notice = QLabel("已请求浏览器打开官方页面。" if requested else "未能打开浏览器，请复制地址后手动打开。")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.address = QLineEdit(url)
        self.address.setReadOnly(True)
        self.address.setAccessibleName("官方页面地址")
        layout.addWidget(self.address)
        actions = QHBoxLayout()
        actions.addStretch()
        self.copy_button = QPushButton("复制官方地址")
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(url))
        actions.addWidget(self.copy_button)
        close = QPushButton("关闭")
        close.clicked.connect(self.close)
        actions.addWidget(close)
        layout.addLayout(actions)
