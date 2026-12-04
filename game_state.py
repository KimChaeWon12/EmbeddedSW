"""붕어빵 굽기, 손님 주문, 메뉴와 점수 기록"""

import random
import sqlite3
from dataclasses import dataclass, field

RECORD_ROWS = 3
OPEN_TIME = 75
GOLDEN_AFTER = 3
FEVER_GOLDEN_AFTER = 2.5
BURNT_AFTER = 6
FEVER_BURNT_AFTER = 5
PRICE = 1000
FEVER_PRICE = 1500
STOCK_LIMIT = 3
PATIENCE = 25
ARRIVAL_INTERVAL = 3
CUSTOMER_KINDS = 10
FEVER_COMBO = 3
FEVER_SECONDS = 15
FLAVORS = ("팥", "슈", "김치")
HELP_STEPS = (
    ("손님 주문", "팥 하나 주세요!", f"{OPEN_TIME}초 동안 주문을 채워요."),
    ("틀 고르기", "방향키로 빈 틀을 골라요.", "A를 눌러 반죽을 넣어요."),
    ("속 고르기", "방향키로 팥을 골라요.", "A를 누르면 굽기 시작!"),
    ("앞면 굽기", "3초 뒤 A로 뒤집어요.", "너무 일찍 뒤집으면 폐기!"),
    ("뒷면 굽기", "다시 3초 뒤 B로 꺼내요.", f"한 면이 {BURNT_AFTER}초면 타요!"),
    ("판매 완료", "한 마리 팔면 1,000원!", "남는 빵은 진열대로 가요."),
)


def score_database(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS earnings (
        id INTEGER PRIMARY KEY, finished TEXT DEFAULT CURRENT_TIMESTAMP,
        revenue INTEGER NOT NULL
    )""")
    return db


@dataclass
class Mold:
    side: str = "empty"
    flavor: int = 0
    started: float = 0
    front_bake_time: float = GOLDEN_AFTER
    ready_after: float = GOLDEN_AFTER
    front_ready_after: float = GOLDEN_AFTER
    burnt_after: float = BURNT_AFTER
    front_burnt_after: float = BURNT_AFTER

    def start_face(self, side, now, fever):
        if side == "back":
            self.front_ready_after = self.ready_after
            self.front_burnt_after = self.burnt_after
            self.front_bake_time = now - self.started
        self.side = side
        self.started = now
        # 굽기 시작한 면은 중간에 피버가 끝나도 익는 시간이 같음
        self.ready_after = FEVER_GOLDEN_AFTER if fever else GOLDEN_AFTER
        self.burnt_after = FEVER_BURNT_AFTER if fever else BURNT_AFTER

    def doneness(self, now):
        elapsed = now - self.started
        if elapsed >= self.burnt_after:
            return "burnt"
        return "golden" if elapsed >= self.ready_after else "raw"


@dataclass
class Customer:
    arrived: float
    remaining: list[int]
    slot: int
    shelf_service_at: float | None = None
    kind: int = 0
    happy_until: float = field(default=0, init=False)

    def receive(self, flavor, count, now):
        self.remaining[flavor] -= count
        self.happy_until = now + 0.5

    def mood(self, now):
        if now < self.happy_until:
            return "기쁜"
        elapsed = now - self.arrived
        if elapsed >= 20:
            return "슬픈"
        if elapsed >= 10:
            return "떨떠름"
        return "기본"


@dataclass(frozen=True)
class Departure:
    kind: int
    mood: str
    until: float


@dataclass
class Game:
    screen: str = "title"
    opened: float = 0
    next_arrival: float = 0
    pause_item: str = "resume"
    paused_at: float = 0
    paused_total: float = 0
    selected: int = 0
    revenue: int = 0
    sold: int = 0
    combo: int = 0
    fever_until: float = 0
    lost: int = 0
    stock: list[int] = field(default_factory=lambda: [0] * len(FLAVORS))
    molds: list[Mold] = field(default_factory=lambda: [Mold() for _ in range(3)])
    customers: list[Customer] = field(default_factory=list)
    departures: dict[int, Departure] = field(default_factory=dict)
    unused_kinds: list[int] = field(default_factory=list)

    database: sqlite3.Connection | None = field(default=None, repr=False)
    records: list = field(default_factory=list)
    title_item: int = 0
    result_item: int = 0
    help_step: int = 0
    record_item: int = 0  # -1은 첫 기록 바로 위에 있는 홈 버튼임
    record_error: str = ""

    def start(self, now):
        self.__init__(screen="playing", opened=now, database=self.database)
        self.next_arrival = now + ARRIVAL_INTERVAL
        self._new_customer(now, 1, 0)

    def _new_customer(self, now, total, slot):
        order = [0] * len(FLAVORS)
        for _ in range(total):
            order[random.randrange(len(FLAVORS))] += 1
        visible = {c.kind for c in self.customers}
        visible.update(d.kind for d in self.departures.values() if now < d.until)
        if not self.unused_kinds:
            self.unused_kinds = list(range(CUSTOMER_KINDS))
        kind = random.choice([k for k in self.unused_kinds if k not in visible])
        self.unused_kinds.remove(kind)
        customer = Customer(now, order, slot, kind=kind)
        self.customers.append(customer)
        return customer

    def deliver(self, customer, flavor, count, now):
        customer.receive(flavor, count, now)
        self.revenue += count * (FEVER_PRICE if now < self.fever_until else PRICE)
        if not any(customer.remaining):
            self.depart(customer, now, True)

    def depart(self, customer, now, sold):
        self.customers.remove(customer)
        if sold:
            self.sold += 1
            if now >= self.fever_until:
                self.combo += 1
                if self.combo == FEVER_COMBO:
                    self.fever_until = min(now + FEVER_SECONDS, self.opened + OPEN_TIME)
                    self.combo = 0
        else:
            self.combo = 0
            self.lost += 1
        self.departures[customer.slot] = Departure(customer.kind, "기쁜" if sold else "화난", now + (1 if sold else 1.5))

    def finish(self):
        self.screen = "result"
        if self.database is not None:
            try:
                with self.database:
                    self.database.execute("INSERT INTO earnings(revenue) VALUES (?)", (self.revenue,))
                    self.database.execute("""
                        DELETE FROM earnings WHERE id NOT IN (
                            SELECT id FROM earnings ORDER BY revenue DESC, id ASC LIMIT ?
                        )
                    """, (RECORD_ROWS,))
            except sqlite3.Error:
                self.record_error = "기록 저장 실패"

    def tick(self, now):
        if self.screen != "playing":
            return
        now -= self.paused_total
        closing = self.opened + OPEN_TIME
        self._serve_waiting_customers(now, closing)
        if now >= closing:
            self.finish()
        elif now >= self.next_arrival:
            self._admit_customer(now, closing)

    def _serve_waiting_customers(self, now, closing):
        events = []
        for customer in self.customers:
            due = customer.shelf_service_at
            if due is not None and due <= now:
                events.append((due, customer, "serve"))
            deadline = customer.arrived + PATIENCE
            if deadline <= now and deadline < closing:
                events.append((deadline, customer, "expire"))

        # 판매랑 퇴장이 겹치면 시간순으로 처리해야 콤보가 맞음
        for when, customer, action in sorted(events, key=lambda event: event[0]):
            if customer not in self.customers:
                continue
            if action == "expire":
                self.depart(customer, when, False)
                continue
            customer.shelf_service_at = None
            for flavor, requested in enumerate(customer.remaining):
                taken = min(requested, self.stock[flavor])
                if taken:
                    self.stock[flavor] -= taken
                    self.deliver(customer, flavor, taken, when)

    def _admit_customer(self, now, closing):
        occupied = {customer.slot for customer in self.customers}
        for slot in range(3):
            departure = self.departures.get(slot)
            if slot in occupied or (departure and now < departure.until):
                continue
            elapsed = now - self.opened
            if elapsed < 25:
                total = random.randint(1, 2)
            elif elapsed < 50:
                total = random.randint(2, 3)
            else:
                total = random.randint(2, 4)
            customer = self._new_customer(now, total, slot)
            if any(requested and count for requested, count in zip(customer.remaining, self.stock)):
                # 재고가 있어도 주문 말풍선은 잠깐 보여 줌
                customer.shelf_service_at = min(now + 1, closing)
            self.next_arrival = now + ARRIVAL_INTERVAL
            break

    def press(self, key, now):
        if self.screen == "playing":
            self.tick(now)
            if self.screen == "playing":
                self._press_playing(key, now)
        elif self.screen == "paused":
            self._press_paused(key, now)
        elif self.screen == "title":
            self._press_title(key, now)
        elif self.screen == "help":
            self._press_help(key)
        elif self.screen == "records":
            self._press_records(key)
        elif self.screen == "record_detail":
            if key in ("A", "B"):
                self.screen = "records"
        elif self.screen == "result":
            self._press_result(key, now)

    def _press_paused(self, key, now):
        if now == self.paused_at:
            return  # 같이 누른 키로 일시정지가 바로 풀리는 것 막음
        if key in ("up", "down"):
            self.pause_item = "finish" if self.pause_item == "resume" else "resume"
        elif key in ("center", "A") and self.pause_item == "finish":
            self.finish()
        elif key in ("center", "A", "B"):
            self.paused_total += now - self.paused_at
            self.screen = "playing"

    def _press_title(self, key, now):
        if key in ("up", "down"):
            self.title_item = 1 if self.title_item == 0 else 0
        elif key in ("left", "right"):
            offset = 1 if key == "right" else -1
            self.title_item = (self.title_item + offset) % 3
        elif key in ("A", "center"):
            if self.title_item == 0:
                self.start(now)
            elif self.title_item == 1:
                self.help_step = 0
                self.screen = "help"
            else:
                self._open_records()

    def _press_help(self, key):
        if key == "B" or (key == "right" and self.help_step == len(HELP_STEPS) - 1):
            self.screen = "title"
        elif key == "right":
            self.help_step += 1
        elif key == "left":
            self.help_step = max(0, self.help_step - 1)

    def _press_records(self, key):
        if key == "B" or (key == "A" and self.record_item == -1):
            self.screen = "title"
        elif key == "A":
            self.screen = "record_detail"
        elif key == "up":
            self.record_item = max(-1, self.record_item - 1)
        elif key == "down":
            self.record_item = min(len(self.records) - 1, self.record_item + 1)
        elif key == "left":
            self.record_item = -1

    def _press_result(self, key, now):
        if key in ("left", "right"):
            self.result_item = 1 - self.result_item
        elif key == "A":
            if self.result_item == 0:
                self.start(now)
            else:
                self.screen = "title"
                self.title_item = 0

    def _open_records(self):
        self.screen = "records"
        self.record_error = ""
        self.records = []
        if self.database is not None:
            try:
                self.records = self.database.execute("""
                    SELECT strftime('%m.%d %H:%M', finished, 'localtime'), revenue
                    FROM earnings ORDER BY revenue DESC, id ASC LIMIT ?
                """, (RECORD_ROWS,)).fetchall()
            except sqlite3.Error:
                self.record_error = "기록 읽기 실패"
        self.record_item = 0 if self.records else -1

    def _press_playing(self, key, now):
        if key == "center":
            self.pause_item = "resume"
            self.paused_at = now
            self.screen = "paused"
            return
        now -= self.paused_total
        mold = self.molds[self.selected]
        if key in ("left", "right", "up", "down"):
            step = 1 if key in ("right", "down") else -1
            if mold.side == "choose":
                mold.flavor = (mold.flavor + step) % len(FLAVORS)
            else:
                self.selected = (self.selected + step) % len(self.molds)
        elif key == "A":
            if mold.side == "empty":
                mold.side = "choose"
            elif mold.side == "choose":
                mold.start_face("front", now, now < self.fever_until)
            elif mold.side == "front":
                state = mold.doneness(now)
                if state == "raw":
                    self.molds[self.selected] = Mold()
                elif state == "golden":
                    mold.start_face("back", now, now < self.fever_until)
        elif key == "B" and mold.side in ("front", "back"):
            self.molds[self.selected] = Mold()
            if mold.side != "back" or mold.doneness(now) != "golden":
                return
            flavor = mold.flavor
            # 같은 맛을 주문했으면 먼저 온 손님부터 받음
            for customer in self.customers:
                if customer.remaining[flavor]:
                    self.deliver(customer, flavor, 1, now)
                    return
            self.stock[flavor] = min(STOCK_LIMIT, self.stock[flavor] + 1)
