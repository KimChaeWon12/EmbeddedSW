"""라즈베리 파이 버튼 입력과 화면 출력"""

import time
from collections import deque
from contextlib import ExitStack
from functools import partial
from pathlib import Path

from game_state import Game, score_database
from game_view import render

# 180도 돌려 쓰는 배치라 상하·좌우랑 A/B를 서로 바꿔 둠
PINS = {"left": 27, "right": 23, "up": 17, "down": 22, "center": 4, "A": 6, "B": 5}


def handle_presses(game, presses):
    screen = game.screen
    for key, pressed_at in presses:
        game.press(key, pressed_at)
        # 메뉴가 바뀌면 같이 눌린 나머지 키는 넘김
        if game.screen != screen:
            break


def listen_for_buttons(stack):
    from gpiozero import Button

    presses = deque()

    def record(key):
        # 화면 그리는 데 걸린 시간 때문에 굽기 판정이 밀리지 않게 누른 시각을 남김
        presses.append((key, time.monotonic()))

    for key, pin in PINS.items():
        button = stack.enter_context(Button(pin, pull_up=True, bounce_time=0.02))
        button.when_pressed = partial(record, key)
    return presses


def main():
    import board
    import digitalio
    from adafruit_rgb_display import st7789

    with ExitStack() as stack:
        def output(pin):
            port = digitalio.DigitalInOut(pin)
            stack.callback(port.deinit)
            return port

        dc, reset, light = output(board.D25), output(board.D24), output(board.D26)
        light.switch_to_output(value=True)
        spi = board.SPI()
        stack.callback(spi.deinit)
        display = st7789.ST7789(spi, width=240, height=240, y_offset=80, rotation=180, cs=None,
                                dc=dc, rst=reset, baudrate=24000000)
        record_dir = Path.home() / ".local" / "share" / "bungeoppang-rush"
        record_dir.mkdir(parents=True, exist_ok=True)
        database = score_database(record_dir / "scores.sqlite3")
        stack.callback(database.close)
        game = Game(database=database)
        presses = listen_for_buttons(stack)
        next_frame = 0
        while True:
            now = time.monotonic()
            batch = []
            while presses and presses[0][1] <= now:
                batch.append(presses.popleft())
            if batch:
                handle_presses(game, batch)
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
