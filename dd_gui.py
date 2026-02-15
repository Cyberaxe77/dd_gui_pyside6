#!/usr/bin/env python3
import sys
import subprocess
import logging
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QPushButton,
    QLabel,
    QFileDialog,
    QComboBox,
    QProgressBar,
    QMessageBox,
    QLineEdit,
)
from PySide6.QtCore import QTimer, QSettings
from worker import DDWorker

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


class DDGui(QMainWindow):
    def __init__(self):
        super().__init__()
        self.iso_path = None
        self.worker = None
        self.devices = []
        self.settings = QSettings('DD_GUI', 'DD_GUI')
        self.init_ui()
        self.load_last_iso()

        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh_devices)
        self.timer.start(3000)

    def init_ui(self):
        self.setWindowTitle("DD GUI - Создание загрузочной флешки")
        self.setMinimumSize(500, 350)
        self.resize(550, 380)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.iso_label = QLabel("Образ: не выбран")
        layout.addWidget(self.iso_label)

        self.iso_btn = QPushButton("Выбрать ISO образ")
        self.iso_btn.clicked.connect(self.select_iso)
        layout.addWidget(self.iso_btn)

        layout.addWidget(QLabel("Устройство:"))

        self.device_combo = QComboBox()
        self.refresh_devices()
        layout.addWidget(self.device_combo)

        layout.addWidget(QLabel("Опции dd (по умолчанию: bs=4M conv=fsync):"))

        self.options_input = QLineEdit()
        self.options_input.setPlaceholderText("Например: bs=1M conv=fdatasync")
        layout.addWidget(self.options_input)

        self.progress_label = QLabel("Готов к записи")
        layout.addWidget(self.progress_label)

        self.progress = QProgressBar()
        layout.addWidget(self.progress)

        self.write_btn = QPushButton("Записать образ")
        self.write_btn.clicked.connect(self.write_image)
        layout.addWidget(self.write_btn)

        self.cancel_btn = QPushButton("Отменить")
        self.cancel_btn.clicked.connect(self.cancel_operation)
        self.cancel_btn.setEnabled(False)
        layout.addWidget(self.cancel_btn)

        layout.addStretch()

    def select_iso(self):
        last_dir = str(self.settings.value('last_iso_dir', ''))
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите ISO образ", last_dir, "ISO файлы (*.iso);;Все файлы (*)"
        )
        if path:
            self.iso_path = path
            self.iso_label.setText(f"Образ: {Path(path).name}")
            self.settings.setValue('last_iso', path)
            self.settings.setValue('last_iso_dir', str(Path(path).parent))
            logging.info(f"Выбран ISO: {path}")

    def load_last_iso(self):
        last_iso = str(self.settings.value('last_iso', ''))
        if last_iso and Path(last_iso).exists():
            self.iso_path = last_iso
            self.iso_label.setText(f"Образ: {Path(last_iso).name}")
            logging.info(f"Загружен последний ISO: {last_iso}")

    def refresh_devices(self):
        current = self.device_combo.currentText()
        new_devices = []

        try:
            result = subprocess.run(
                ["lsblk", "-d", "-n", "-o", "NAME,SIZE,TYPE,RM"],
                capture_output=True,
                text=True,
            )
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[2] == "disk":
                    device_type = "flash-накопитель" if parts[3] == "1" else "диск"
                    new_devices.append(f"/dev/{parts[0]} ({parts[1]}) {device_type}")
        except Exception as e:
            logging.error(f"Ошибка получения списка устройств: {e}")

        if new_devices != self.devices:
            self.device_combo.clear()
            for device in new_devices:
                self.device_combo.addItem(device)

            new_set = set(new_devices)
            old_set = set(self.devices)
            added = new_set - old_set

            if added:
                idx = new_devices.index(list(added)[0])
                self.device_combo.setCurrentIndex(idx)
            elif current in new_devices:
                self.device_combo.setCurrentIndex(new_devices.index(current))

            self.devices = new_devices

    def write_image(self):
        if not self.iso_path:
            QMessageBox.warning(self, "Ошибка", "Выберите ISO образ")
            return

        if not Path(self.iso_path).exists():
            QMessageBox.warning(self, "Ошибка", "ISO файл не найден. Выберите файл заново.")
            self.iso_path = None
            self.iso_label.setText("Образ: не выбран")
            logging.error(f"ISO файл не существует: {self.iso_path}")
            return

        if self.device_combo.count() == 0:
            QMessageBox.warning(self, "Ошибка", "Выберите устройство")
            return

        device = self.device_combo.currentText().split()[0]

        reply = QMessageBox.question(
            self,
            "Подтверждение",
            f"Все данные на {device} будут удалены!\nПродолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.timer.stop()
            self.write_btn.setEnabled(False)
            self.cancel_btn.setEnabled(True)
            self.iso_btn.setEnabled(False)
            self.device_combo.setEnabled(False)
            self.options_input.setEnabled(False)
            self.progress.setValue(0)
            self.progress_label.setText("Размонтирование разделов...")

            options = self.options_input.text().strip()
            self.worker = DDWorker(self.iso_path, device, options)
            self.worker.progress.connect(self.update_progress)
            self.worker.status.connect(self.update_status)
            self.worker.finished.connect(self.on_finished)
            self.worker.start()
            logging.info(f"Начата запись {self.iso_path} на {device}")

    def update_progress(self, value):
        self.progress.setValue(value)

    def update_status(self, message):
        self.progress_label.setText(message)
        logging.info(message)

    def cancel_operation(self):
        if self.worker and self.worker.isRunning():
            reply = QMessageBox.question(
                self,
                "Подтверждение отмены",
                "Прервать операцию записи?\nУстройство может остаться в нерабочем состоянии.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.worker.cancel()
                self.progress_label.setText("Отмена операции...")
                logging.warning("Пользователь отменил операцию")

    def on_finished(self, success, message):
        self.timer.start(3000)
        self.write_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.iso_btn.setEnabled(True)
        self.device_combo.setEnabled(True)
        self.options_input.setEnabled(True)
        self.progress_label.setText("Готов к записи")

        if success:
            QMessageBox.information(self, "Успех", message)
            logging.info(f"Операция завершена успешно: {message}")
        else:
            QMessageBox.critical(self, "Ошибка", message)
            logging.error(f"Операция завершена с ошибкой: {message}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DDGui()
    window.show()
    sys.exit(app.exec())
