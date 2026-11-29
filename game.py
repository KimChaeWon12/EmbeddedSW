"""붕어빵 러쉬 — Raspberry Pi, ST7789 240×240, GPIO joystick and buttons."""

import math
import random
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OPEN_TIME = 60
PATIENCE = 25
ARRIVAL_INTERVAL = 5
FLAVORS = ("팥", "슈크림")
PINS = {"left": 23, "right": 27, "up": 17, "down": 22, "center": 4, "A": 5, "B": 6}


def score_database(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS scores (
        id INTEGER PRIMARY KEY, finished TEXT DEFAULT CURRENT_TIMESTAMP,
        score INTEGER NOT NULL, sold INTEGER NOT NULL
    )""")
    return db


@dataclass
class Mold:
    side: str = "empty"
    flavor: int = 0
    started: float = 0

    def doneness(self, now):
        elapsed = now - self.started
        if elapsed >= 5:
            return "burnt"
        return "golden" if elapsed >= 3 else "raw"


@dataclass
class Customer:
    arrived: float
    remaining: list[int]
    slot: int


@dataclass
class Game:
    screen: str = "title"
    opened: float = 0
    next_arrival: float = 0
    paused_at: float = 0
    paused_total: float = 0
    first: bool = True
    selected: int = 0
    sold: int = 0
    lost: int = 0
    stock: list[int] = field(default_factory=lambda: [0, 0])
    molds: list[Mold] = field(default_factory=lambda: [Mold() for _ in range(3)])
    customers: list[Customer] = field(default_factory=list)
    notices: dict = field(default_factory=dict)
    message: str = ""
    message_until: float = 0

    database: sqlite3.Connection | None = field(default=None, repr=False)
    records: list = field(default_factory=list)
    record_page: int = 0
    return_screen: str = "title"
    record_error: str = ""

    @property
    def score(self):
        return 2 * self.sold - self.lost

    def start(self, now):
        self.__init__(screen="playing", opened=now, database=self.database)
        self.customers.append(Customer(now, [1, 0], 0))

    def depart(self, customer, now, sold):
        self.customers.remove(customer)
        self.sold += int(sold)
        self.lost += int(not sold)
        self.notices[customer.slot] = ("판매 완료 +2" if sold else "손님 떠남 -1", now + 1.2)
        if self.first:
            self.first = False
            self.next_arrival = now

    def finish(self):
        self.screen = "result"
        if self.database is not None:
            try:
                with self.database:
                    self.database.execute("INSERT INTO scores(score, sold) VALUES (?, ?)",
                                          (self.score, self.sold))
            except sqlite3.Error:
                self.record_error = "기록 저장 실패"

    def tick(self, now):
        if self.screen != "playing":
            return
        now -= self.paused_total
        closing = self.opened + OPEN_TIME
        for customer in self.customers.copy():
            deadline = customer.arrived + PATIENCE
            if deadline <= now and deadline < closing:
                self.depart(customer, deadline, False)
        if now >= closing:
            self.finish()
            return
        if self.first or now < self.next_arrival:
            return
        occupied = {customer.slot for customer in self.customers}
        for slot in range(3):
            if slot in occupied or self.notices.get(slot, ("", 0))[1] > now:
                continue
            total = random.randint(1, 3 if now - self.opened < 30 else 5)
            red = random.randint(0, total)
            customer = Customer(now, [red, total - red], slot)
            self.customers.append(customer)
            for flavor, requested in enumerate(customer.remaining):
                taken = min(requested, self.stock[flavor])
                self.stock[flavor] -= taken
                customer.remaining[flavor] -= taken
            if sum(customer.remaining) < total:
                self.message = f"진열대 → {slot + 1}번 봉지"
                self.message_until = now + 1.1
            if not any(customer.remaining):
                self.depart(customer, now, True)
            self.next_arrival = now + ARRIVAL_INTERVAL
            break

    def press(self, key, now):
        previous = self.screen
        if self.screen == "paused":
            if now == self.paused_at:
                return  # Ignore a second button from the same input sample.
            if key == "A":
                self.finish()
            elif key == "B":
                self.paused_total += now - self.paused_at
                self.screen = "playing"
            return
        self.tick(now)
        if self.screen != "playing":
            if previous == "playing":
                return
            if self.screen == "records":
                if key == "B":
                    self.screen = self.return_screen
                elif key in ("right", "down") and (self.record_page + 1) * 3 < len(self.records):
                    self.record_page += 1
                elif key in ("left", "up"):
                    self.record_page = max(0, self.record_page - 1)
            elif key == "B":
                self.return_screen, self.screen = self.screen, "records"
                self.record_page = 0
                self.records = []
                if self.database is not None:
                    try:
                        self.records = self.database.execute("""
                            SELECT strftime('%m/%d %H:%M', finished, 'localtime'), score, sold
                            FROM scores ORDER BY id DESC
                        """).fetchall()
                    except sqlite3.Error:
                        self.record_error = "기록 읽기 실패"
            elif key == "A":
                self.start(now)
            return
        if key == "center":
            self.paused_at = now
            self.screen = "paused"
            return
        now -= self.paused_total
        mold = self.molds[self.selected]
        if key in ("left", "right", "up", "down"):
            if mold.side == "choose":
                mold.flavor = 1 - mold.flavor
            else:
                self.selected = (self.selected + (1 if key in ("right", "down") else -1)) % 3
        elif key == "A":
            if mold.side == "empty":
                mold.side = "choose"
            elif mold.side == "choose":
                mold.side, mold.started = "front", now
            elif mold.side == "front" and mold.doneness(now) == "golden":
                mold.side, mold.started = "back", now
        elif key == "B" and mold.side in ("front", "back"):
            self.molds[self.selected] = Mold()
            self.message = "폐기 · 굽기 상태"
            if mold.side == "back" and mold.doneness(now) == "golden":
                for customer in self.customers:
                    if customer.remaining[mold.flavor]:
                        customer.remaining[mold.flavor] -= 1
                        self.message = f"{customer.slot + 1}번 봉지에 {FLAVORS[mold.flavor]} 추가"
                        if not any(customer.remaining):
                            self.depart(customer, now, True)
                        break
                else:
                    self.stock[mold.flavor] += 1
                    self.message = f"{FLAVORS[mold.flavor]} 1개 진열"
            self.message_until = now + 1.1


@lru_cache
def font(size):
    return ImageFont.truetype("D2Coding-Ver1.3.2-20180524-all.ttc", size)


INK = "#312222"
CREAM = "#fff1ce"
HONEY = "#ffbf60"
MINT = "#94e2c9"
MUTED = "#d2b8aa"


def fish(draw, x, y, color):
    draw.polygon([(x-14, y), (x-26, y-10), (x-24, y), (x-26, y+10)], fill=color)
    draw.ellipse((x-17, y-12, x+23, y+12), fill=color)
    draw.arc((x+2, y-9, x+14, y+10), 80, 270, fill=INK)
    draw.ellipse((x+13, y-5, x+16, y-2), fill=INK)
    for dx in (-9, -3):
        draw.arc((x+dx, y-4, x+dx+5, y+2), -70, 70, fill=INK)


def draw_shelf(draw, stock):
    draw.rounded_rectangle((3, 197, 236, 224), radius=4, fill="#654334")
    for x in range(5, 235, 10):
        stripe = "#f2b1a2" if (x - 5) % 20 else "#ffe3bc"
        draw.rounded_rectangle((x, 197, x + 9, 202), radius=2, fill=stripe)
    draw.text((24, 213), "진열대", font=font(12), fill=CREAM, anchor="mm")
    draw.line((44, 205, 44, 220), fill="#a27558")
    for slot, (name, count) in enumerate(zip(FLAVORS, stock)):
        x = 62 + 93 * slot
        glaze = ("#de936d", "#f6c567")[slot]
        draw.ellipse((x-14, 215, x+14, 221), fill="#a9c9c1")
        draw.ellipse((x-13, 214, x+13, 218), fill="#f5efda")
        # Keep large orders legible: stack up to three pastries, then show the exact count.
        for layer in range(min(count, 3)):
            y = 212 - 3 * layer
            draw.polygon([(x-5, y), (x-12, y-4), (x-11, y+3)], fill=glaze, outline=INK)
            draw.ellipse((x-7, y-5, x+10, y+4), fill=glaze, outline=INK)
            draw.arc((x-4, y-2, x, y+2), 290, 80, fill="#a86d46")
            draw.point((x+6, y-1), fill=INK)
            draw.line((x+5, y+1, x+7, y+1), fill="#e28d83")
        draw.text((x+17, 213), f"{name} {count}개", font=font(12), fill=CREAM, anchor="lm")


def customer_face(draw, x, y, slot, impatient):
    fur, hat = [("#f8c784", "#df766d"), ("#ffdfc7", "#82bbac"),
                ("#dfae87", "#aea3da")][slot]
    # A round bear, a rabbit with long ears, and a pointed-eared kitten.
    for direction in (-1, 1):
        ear = x + direction * 10
        if slot == 2:
            draw.polygon([(ear-4, y-5), (ear+direction*3, y-16), (ear+4, y-5)], fill=fur)
        else:
            tip = y - (18 if slot == 1 else 13)
            draw.ellipse((ear-4, tip, ear+4, y-4), fill=fur)
            draw.ellipse((ear-2, tip+2, ear+2, y-7), fill="#e79a87")
    draw.rounded_rectangle((x-14, y-10, x+14, y+10), radius=9, fill=fur)
    draw.pieslice((x-9, y-15, x+9, y+1), 180, 360, fill=hat)
    draw.rounded_rectangle((x-10, y-9, x+10, y-6), radius=2, fill=hat)
    draw.ellipse((x-2, y-18, x+3, y-14), fill=CREAM)
    for dx in (-6, 6):
        draw.ellipse((x+dx-1, y-2, x+dx+1, y+1), fill=INK)
        draw.ellipse((x+dx-3, y+3, x+dx+2, y+5), fill="#ef9b89")
    if impatient:
        draw.ellipse((x-2, y+3, x+2, y+7), fill=INK)
    else:
        draw.arc((x-3, y, x+3, y+6), 10, 170, fill=INK)
    draw.rounded_rectangle((x-10, y+9, x+10, y+12), radius=2, fill=hat)


def render(game, now):
    image = Image.new("RGB", (240, 240), INK)
    draw = ImageDraw.Draw(image)

    def label(x, y, text, size=13, color=CREAM):
        draw.text((x, y), text, font=font(size), fill=color, anchor="mm")

    if game.screen != "playing":
        for x in range(0, 240, 24):
            draw.rounded_rectangle((x, -9, x+23, 16), radius=7,
                                   fill=HONEY if x % 48 else "#d86549")
        if game.screen == "paused":
            fish(draw, 120, 55, HONEY)
            label(120, 88, "일시정지", 19, MINT)
            label(120, 119, "정말 종료하시겠습니까?", 20)
            label(120, 160, "A  종료하고 점수 저장", 16, HONEY)
            label(120, 193, "B  계속하기", 18, MINT)
            return image
        if game.screen == "records":
            label(120, 38, "붕어빵 영업일지", 23)
            if game.records:
                best = max(score for _, score, _ in game.records)
                label(120, 67, f"최고 기록  {best}점", 18, HONEY)
                start = game.record_page * 3
                for row, (date, score, sold) in enumerate(game.records[start:start+3]):
                    y = 101 + row * 30
                    draw.rounded_rectangle((7, y-12, 232, y+12), radius=5, fill="#483535")
                    label(56, y, date, 14)
                    label(146, y, f"{sold}봉지", 14)
                    label(202, y, f"{score}점", 16, MINT)
                label(120, 192, f"{game.record_page+1} / {(len(game.records)+2)//3}", 14)
            else:
                label(120, 120, game.record_error or "첫 영업을 마치면 기록돼요", 15, HONEY)
            label(120, 220, "방향키  페이지    B  돌아가기", 13)
            return image
        fish(draw, 120, 55, HONEY)
        if game.screen == "title":
            label(120, 95, "붕어빵 러쉬", 34)
            label(120, 137, "마감까지 60초", 17, HONEY)
            label(120, 164, "한 면씩 3초 굽기 · 5초면 타요")
        else:
            label(120, 95, "영업 마감", 30)
            label(120, 137, f"판매 {game.sold}봉지  ·  떠난 손님 {game.lost}명")
            label(120, 164, f"최종 점수  {game.score}점", 20, HONEY)
        draw.rounded_rectangle((40, 180, 200, 210), radius=12, fill=MINT)
        label(120, 195, "A  영업 시작" if game.screen == "title" else "A  다시 시작", 17, INK)
        label(120, 225, game.record_error or "B  점수 기록", 14, HONEY)
        return image

    now -= game.paused_total
    label(44, 14, "붕어빵 러쉬", 14, HONEY)
    label(133, 14, f"{game.score}점")
    label(202, 14, f"{math.ceil(game.opened + OPEN_TIME - now)}초", 18, MINT)
    by_slot = {c.slot: c for c in game.customers}
    for i, mold in enumerate(game.molds):
        x = 3 + 79*i
        cx = x + 37
        customer = by_slot.get(i)
        note, until = game.notices.get(i, ("", 0))
        if customer:
            wait = math.ceil(customer.arrived + PATIENCE - now)
            draw.rounded_rectangle((x, 28, x+75, 67), radius=8, fill=CREAM)
            draw.polygon([(x+13, 65), (x+23, 65), (x+17, 72)], fill=CREAM)
            items = [(flavor, count) for flavor, count in zip(FLAVORS, customer.remaining) if count]
            top = 39 if len(items) == 2 else 48
            for row, (flavor, count) in enumerate(items):
                label(cx, top + row * 17, f"{flavor} {count}개", 14, INK)
            customer_face(draw, x+17, 90, i, wait <= 5)
            label(x+54, 79, f"{i+1}번", 12, MUTED)
            label(x+54, 95, f"{wait}초", 15, "#ffad95" if wait <= 5 else MINT)
        elif now < until:
            status, points = note.rsplit(" ", 1)
            draw.rounded_rectangle((x+6, 44, x+69, 86), radius=6, fill="#493731")
            label(cx, 56, status, 12)
            label(cx, 74, points, 16, MINT if points.startswith("+") else HONEY)
        else:
            draw.rounded_rectangle((x+6, 54, x+69, 77), radius=6, fill="#493731")
            label(cx, 65, "빈자리", 12, MUTED)
        active = i == game.selected
        draw.rounded_rectangle((x, 107, x+75, 194), radius=9, fill="#483535",
                               outline=HONEY if active else "#74584b", width=3 if active else 1)
        label(cx, 121, f"틀 {i+1}", 12, MUTED)
        if mold.side == "choose":
            label(cx, 148, "속 선택", 13)
            label(cx, 178, f"‹{FLAVORS[mold.flavor]}›", 15, HONEY)
        elif mold.side == "empty":
            draw.ellipse((cx-23, 141, cx+23, 165), outline=MUTED)
            label(cx, 183, "A 반죽", 13)
        else:
            state = mold.doneness(now)
            color = {"raw": "#f4ddb3", "golden": HONEY, "burnt": "#795044"}[state]
            fish(draw, cx, 149, color)
            label(cx, 169, FLAVORS[mold.flavor], 12)
            hint = "B 폐기" if state == "burnt" else ("앞면" if mold.side == "front" else "뒷면")
            if state == "golden":
                hint = "A 뒤집기" if mold.side == "front" else "B 꺼내기"
            label(cx, 184, hint, 13, MINT if state == "golden" else CREAM)
    draw_shelf(draw, game.stock)
    footer = "A 조작 · B 꺼내기 · 가운데 정지"
    if game.molds[game.selected].side == "choose":
        footer = "방향키로 맛 선택 · A 확정"
    label(120, 232, game.message if now < game.message_until else footer, 13)
    return image


def main():
    import board
    import digitalio
    from adafruit_rgb_display import st7789
    from gpiozero import Button

    with ExitStack() as stack:
        def output(pin):
            port = digitalio.DigitalInOut(pin)
            stack.callback(port.deinit)
            return port

        dc, reset, light = output(board.D25), output(board.D24), output(board.D26)
        light.switch_to_output(value=True)
        spi = board.SPI()
        stack.callback(spi.deinit)
        display = st7789.ST7789(spi, width=240, height=240, y_offset=80, rotation=0, cs=None,
                                dc=dc, rst=reset, baudrate=24000000)
        buttons = {key: stack.enter_context(Button(pin, pull_up=True)) for key, pin in PINS.items()}
        record_dir = Path.home() / ".local" / "share" / "bungeoppang-rush"
        record_dir.mkdir(parents=True, exist_ok=True)
        database = score_database(record_dir / "scores.sqlite3")
        stack.callback(database.close)
        game = Game(database=database)
        stable = {key: button.is_pressed for key, button in buttons.items()}
        raw = stable.copy()
        changed = dict.fromkeys(buttons, time.monotonic())
        next_frame = 0
        while True:
            now = time.monotonic()
            # Process each debounced press once, including while another key is held.
            for key, button in buttons.items():
                pressed = button.is_pressed
                if raw[key] != pressed:
                    raw[key], changed[key] = pressed, now
                elif stable[key] != pressed and now - changed[key] >= 0.02:
                    stable[key] = pressed
                    if pressed:
                        game.press(key, now)
                        next_frame = 0
            game.tick(now)
            if now >= next_frame:
                display.image(render(game, now))
                next_frame = now + (0.1 if game.screen == "playing" else 1)
            time.sleep(0.005)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
