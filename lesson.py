"""A separate, scripted walkthrough. No callbacks to the live server."""

from PySide6.QtCore import QTimer

from ui import refresh

# page, heading, prompt, target action
STEPS = [
    (
        0,
        "Запуск для друзей",
        "Выберите «Для друзей» и нажмите «Запустить сервер». В реальной игре режим «Только на ПК» оставляет мир доступным лишь на этом компьютере.",
        "start_btn",
    ),
    (
        0,
        "Проверка соединения",
        "Нажмите «Проверить связь». В первой строке вы увидите ответ на этом ПК, во второй — ответ через интернет.",
        "check_btn",
    ),
    (
        0,
        "Приглашение",
        "Нажмите «Скопировать приглашение». Оно содержит адрес и версию игры. Здесь буфер обмена не изменится. Настоящий адрес меняется после перезапуска.",
        "invite",
    ),
    (
        1,
        "Допуск игрока",
        "Введите любой учебный ник, например Alex, и нажмите «Добавить». Учитывайте заглавные буквы. Без проверки Microsoft ник можно скопировать.",
        "add",
    ),
    (
        4,
        "Кто в игре",
        "Введите list и нажмите «Отправить». Это покажет игроков в мире. Чтобы передать ошибку, выделите строку в журнале и скопируйте её.",
        "send_btn",
    ),
    (
        0,
        "Остановка",
        "Нажмите «Остановить и сохранить». В настоящем мире дождитесь выключения сервера, прежде чем менять моды или создавать копию.",
        "stop_btn",
    ),
    (
        3,
        "Защита мира",
        "Нажмите «Создать копию». В копию входят мир и настройки. Оставьте её у себя, для друзей есть отдельный ZIP с модами.",
        "backup_btn",
    ),
    (
        2,
        "Моды для друзей",
        "Снимите галочку у «ServerTools.jar», он нужен только серверу. Оставьте «MoreTrees.jar» и нажмите «Собрать ZIP для друзей».",
        "pack_btn",
    ),
    (
        2,
        "Готово!",
        "Вы прошли весь путь. В реальной игре отправьте друзьям ZIP с общими модами и свежее приглашение. Нажмите «Вернуться к серверу» или повторите шаги.",
        None,
    ),
]


class Training:
    def lesson(self, index):
        self.step = index % len(STEPS)
        page, title, info, key = STEPS[self.step]
        self.progress.setText(f"Шаг {self.step + 1} из {len(STEPS)}    ·    {title}")
        self.prompt.setText(info)
        prev, skip, leave = self.lesson_controls
        prev.setVisible(self.step > 0)
        skip.setText("Пропустить" if key else "Пройти заново")
        leave.setText("Выйти из обучения" if key else "Вернуться к серверу")
        self.ready = self.running = 1 <= self.step <= 5
        self.players_text = "1/10 игроков"
        self.public = True
        self.host = "friends.example" if self.running else ""
        self.modes.button(0).setChecked(True)
        self.results = ["Доступен  ·  1 мс", "Доступен  ·  42 мс"] if 2 <= self.step <= 5 else ["", ""]
        self.names = ["Vlad"] + ([self.example_name] if self.step >= 4 else [])
        self.nick.clear()
        self.command.clear()
        self.roster()
        self.reload_mods()
        self.reload_archives()
        self.log.setPlainText("Учебный сервер запущен.\nВ мир вошёл Vlad.\nВ белом списке 2 игрока.")
        self.navigate(page)
        self.controls()
        self.mark_goal()
        if self.step == 3:
            self.nick.setFocus()
        elif self.step == 4:
            self.command.setFocus()

    def mark_goal(self):
        page, _, _, key = STEPS[self.step]
        expected = getattr(self, key) if key else None
        for widget in [
            self.nick,
            self.command,
            self.jarlist,
            self.start_btn,
            self.stop_btn,
            self.check_btn,
            self.invite,
            self.add,
            self.send_btn,
            self.backup_btn,
            self.pack_btn,
        ]:
            widget.setProperty(
                "guide",
                widget is expected
                or (self.step, widget) in [(3, self.nick), (4, self.command), (7, self.jarlist)],
            )
            refresh(widget)
        if self.stack.currentIndex() != page:
            self.feedback("Чтобы продолжить, откройте вкладку «" + self.tabs.button(page).text() + "».")
        elif expected:
            QTimer.singleShot(0, self, self.reveal_action)

    def reveal_action(self):
        page, _, _, key = STEPS[self.step]
        if key and self.stack.currentIndex() == page:
            self.stack.currentWidget().ensureWidgetVisible(getattr(self, key), 10, 18)

    def practice(self, action):
        page, _, _, key = STEPS[self.step]
        if not key:
            return self.feedback("Тренировка завершена. Нажмите «Вернуться к серверу».")
        if self.stack.currentIndex() != page or action is not getattr(self, key):
            self.navigate(page)
            return self.feedback("Это учебный режим. Попробуйте действие, указанное в подсказке сверху.")
        if self.step == 0 and not self.public:
            return self.feedback("Для этого шага выберите режим «Для друзей».")
        if self.step == 3:
            self.example_name = self.nick.text().strip()
        if self.step == 4 and self.command.text().strip().lstrip("/") != "list":
            return self.feedback("В учебной консоли введите команду list.")
        if self.step == 7 and self.selected() != ["MoreTrees.jar"]:
            return self.feedback("Нужна только галочка рядом с MoreTrees.jar.")
        done = (
            "Сервер запущен.",
            "Оба адреса доступны.",
            "Приглашение подготовлено.",
            "Игрок добавлен.",
            "Ответ на list — в игре 1 из 10 игроков, Vlad.",
            "Мир сохранён.",
            "Копия создана.",
            "ZIP готов. В него вошёл MoreTrees.jar.",
        )
        msg = done[self.step]
        self.lesson(self.step + 1)
        self.feedback("Тренировка   ·   " + msg)
