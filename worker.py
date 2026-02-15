#!/usr/bin/env python3
import subprocess
import logging
from pathlib import Path
from PySide6.QtCore import QThread, Signal


class DDWorker(QThread):
    progress = Signal(int)
    status = Signal(str)
    finished = Signal(bool, str)
    
    def __init__(self, iso_path, device, options=''):
        super().__init__()
        self.iso_path = iso_path
        self.device = device
        self.options = options
        self.process = None
        self._cancelled = False
        
    def cancel(self):
        self._cancelled = True
        if self.process:
            try:
                self.process.terminate()
                logging.info("Процесс dd прерван")
            except Exception as e:
                logging.error(f"Ошибка при прерывании процесса: {e}")
        
    def unmount_device(self, device):
        try:
            result = subprocess.run(
                ['lsblk', '-ln', '-o', 'NAME,MOUNTPOINT', device],
                capture_output=True,
                text=True
            )
            
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    mountpoint = parts[1]
                    partition = f"/dev/{parts[0]}"
                    try:
                        subprocess.run(['pkexec', 'umount', partition], check=True)
                        logging.info(f"Размонтирован раздел: {partition}")
                    except subprocess.CalledProcessError as e:
                        logging.warning(f"Не удалось размонтировать {partition}: {e}")
        except Exception as e:
            logging.error(f"Ошибка при размонтировании: {e}")
    
    def run(self):
        try:
            if self._cancelled:
                self.finished.emit(False, "Операция отменена")
                return
                
            self.status.emit("Размонтирование разделов...")
            self.unmount_device(self.device)
            
            if self._cancelled:
                self.finished.emit(False, "Операция отменена")
                return
            
            self.status.emit("Запись образа...")
            
            cmd = ['pkexec', 'dd', f'if={self.iso_path}', f'of={self.device}']
            
            if self.options:
                for opt in self.options.split():
                    if opt and '=' in opt:
                        cmd.append(opt)
            else:
                cmd.extend(['bs=4M', 'conv=fsync'])
            
            cmd.append('status=progress')
            
            logging.info(f"Выполнение команды: {' '.join(cmd)}")
            
            self.process = subprocess.Popen(cmd, stderr=subprocess.PIPE, 
                                      universal_newlines=True)
            
            total_size = Path(self.iso_path).stat().st_size
            
            for line in self.process.stderr:
                if self._cancelled:
                    self.process.terminate()
                    self.finished.emit(False, "Операция отменена пользователем")
                    return
                    
                if 'bytes' in line:
                    try:
                        parts = line.split()
                        bytes_written = int(parts[0])
                        progress = int((bytes_written / total_size) * 100)
                        self.progress.emit(min(progress, 100))
                    except Exception as e:
                        logging.debug(f"Ошибка парсинга прогресса: {e}")
            
            self.process.wait()
            
            if self._cancelled:
                self.finished.emit(False, "Операция отменена")
                return
                
            if self.process.returncode == 0:
                self.progress.emit(100)
                self.status.emit("Завершено")
                self.finished.emit(True, "Образ успешно записан!")
            elif self.process.returncode == 126 or self.process.returncode == 127:
                self.finished.emit(False, "Отказано в доступе. Требуются права администратора.")
            else:
                self.finished.emit(False, f"Ошибка записи (код: {self.process.returncode})")
        except FileNotFoundError:
            self.finished.emit(False, "Команда dd или pkexec не найдена")
            logging.error("dd или pkexec не установлены")
        except Exception as e:
            self.finished.emit(False, f"Ошибка: {str(e)}")
            logging.error(f"Исключение в worker: {e}", exc_info=True)
