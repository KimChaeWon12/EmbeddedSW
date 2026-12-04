"""240×240 게임 화면 그리기"""

import math
from functools import lru_cache, partial
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from game_state import BURNT_AFTER, FEVER_COMBO, Customer, FLAVORS, Game, HELP_STEPS, Mold, OPEN_TIME, PATIENCE, RECORD_ROWS


@lru_cache
def font(size):
    return ImageFont.truetype("D2Coding-Ver1.3.2-20180524-all.ttc", size)


ART_DIR = Path(__file__).with_name("image")

INK = "#312222"
CREAM = "#fff1ce"
PAPER = "#ffe5bf"
COCOA = "#492619"


def load_screen(filename):
    with Image.open(ART_DIR / filename) as source:
        return source.convert("RGB").resize((240, 240), Image.Resampling.LANCZOS)


@lru_cache
def counter_art():
    return load_screen("게임화면1.png")


def draw_fever_stage(board):
    # 원본에 그려진 손님은 주변 하늘이랑 불꽃으로 가림
    sky = board.crop((84, 27, 104, 50)).resize((193, 68), Image.Resampling.BICUBIC)
    flames = board.crop((10, 65, 38, 93))
    band = Image.new("RGB", (sky.width, flames.height))
    for i, x in enumerate(range(0, band.width, flames.width)):
        band.paste(flames if i % 2 else ImageOps.mirror(flames), (x, 0))
    fade = Image.linear_gradient("L").resize(band.size)
    sky.paste(band, (0, sky.height-band.height), fade)
    board.paste(sky, (39, 25))
    board.paste(board.crop((0, 25, 240, 95)).resize((240, 79)), (0, 25))


@lru_cache
def round_background(fever):
    filename = "피버타임_게임화면.png" if fever else "게임화면2.png"
    board = load_screen(filename)
    base = counter_art()
    if fever:
        draw_fever_stage(board)
    else:
        board.paste(base.crop((0, 31, 240, 96)).resize((240, 71)), (0, 25))
    board.paste(base.crop((0, 96, 240, 132)), (0, 96))
    return board


@lru_cache
def filling_icon(flavor, size):
    with Image.open(ART_DIR / "flavor" / f"{FLAVORS[flavor]}.png") as source:
        alpha = source.getchannel("A")
        bounds = alpha.point(lambda value: 255 if value > 100 else 0).getbbox()
        icon = source.crop(bounds)
    icon.thumbnail((size, size), Image.Resampling.LANCZOS)
    return icon


def paste_filling(image, flavor, size, cx, cy):
    icon = filling_icon(flavor, size)
    image.paste(icon, (cx - icon.width // 2, cy - icon.height // 2), icon)


@lru_cache
def mold_panel(slot, selected, choosing):
    # 속 고르는 화살표는 게임화면1에만 있음
    art = counter_art() if choosing else round_background(False)
    panel = art.crop((0, 132, 81, 218)).resize((80, 86))
    number = art.crop((slot * 78 + 25, 133, slot * 78 + 61, 149))
    panel.paste(number, (25, 1))
    if selected:
        ImageDraw.Draw(panel).rounded_rectangle((1, 6, 78, 82), radius=7,
                                                outline="#ffbc25", width=2)
        panel.paste(number, (25, 1))
    return panel


@lru_cache
def pastry_art():
    # 줄이고 나면 테두리가 뭉개져서 원본에서 먼저 따 둠
    with Image.open(ART_DIR / "게임화면1.png") as source:
        bounds = (165, 149, 232, 191)
        crop = tuple(round(v * source.width / 240) for v in bounds)
        pastry = source.crop(crop).convert("RGBA")
    mask = pastry.getchannel("R").point(lambda red: 255 if red > 150 else 0)
    ImageDraw.floodfill(mask, (mask.width // 2, mask.height // 2), 128)
    mask = mask.point(lambda value: 255 if value == 128 else 0)
    # 눈이랑 입까지 지워지지 않게 바깥 배경만 걷어 냄
    ImageDraw.floodfill(mask, (0, 0), 128)
    mask = mask.point(lambda value: 0 if value == 128 else 255)
    radius = max(1, round(pastry.width / 67))
    pastry.putalpha(mask.filter(ImageFilter.MaxFilter(2 * radius + 1)))
    return pastry.resize((67, 42), Image.Resampling.LANCZOS)


@lru_cache
def baking_pastry(state):
    pastry = pastry_art()
    mask = pastry.getchannel("A")
    if state != "golden":
        palette = ("#946742", "#ffefd2") if state == "raw" else ("#30180e", "#95583c")
        pastry = ImageOps.colorize(pastry.convert("L"), *palette).convert("RGBA")
    pastry.putalpha(mask)
    return pastry


def pastry_at(elapsed, ready_after, burnt_after=BURNT_AFTER):
    darken_after = ready_after + 1
    if elapsed < ready_after:
        return Image.blend(baking_pastry("raw"), baking_pastry("golden"), elapsed / ready_after)
    if elapsed <= darken_after:
        return baking_pastry("golden")
    if elapsed < burnt_after:
        progress = (elapsed - darken_after) / (burnt_after - darken_after)
        return Image.blend(baking_pastry("golden"), baking_pastry("burnt"), progress)
    return baking_pastry("burnt")


# 손님마다 여백이 달라서 등분하면 얼굴이 잘림
CUSTOMER_CUTS = {
    "피버타임기본": (670, (263, 505, 748, 973), (261, 503, 739, 994)),
    "피버타임기쁜": (393, (387, 767, 1175, 1566), (370, 768, 1171, 1576)),
    "기본": (670, (256, 503, 744, 972), (258, 503, 742, 995)),
    "떨떠름": (392, (404, 798, 1197, 1562), (388, 780, 1180, 1600)),
    "슬픈": (391, (395, 787, 1178, 1541), (389, 764, 1178, 1582)),
    "기쁜": (391, (399, 784, 1181, 1573), (389, 779, 1171, 1580)),
    "화난": (393, (409, 785, 1180, 1572), (407, 789, 1179, 1570)),
}


@lru_cache
def customer_sprites(mood):
    middle, upper, lower = CUSTOMER_CUTS[mood]
    sprites = []
    with Image.open(ART_DIR / "손님" / f"{mood}버전.png") as sheet:
        for top, bottom, cuts in ((0, middle, upper), (middle, sheet.height, lower)):
            edges = (0, *cuts, sheet.width)
            for left, right in zip(edges, edges[1:]):
                cell = sheet.crop((left, top, right, bottom))
                bounds = cell.getchannel("A").point(lambda alpha: 255 if alpha > 40 else 0).getbbox()
                sprite = cell.crop(bounds)
                sprite.thumbnail((50, 52), Image.Resampling.LANCZOS)
                sprites.append(sprite)
    return sprites


@lru_cache
def title_frame(item):
    frame = load_screen("시작화면.png")
    left, cy = ((51, 159), (37, 192), (127, 192))[item]
    with Image.open(ART_DIR / "선택화살표.png") as arrow:
        frame.paste(arrow, (left - arrow.width, cy - arrow.height // 2), arrow)
    return frame


@lru_cache
def result_art(item):
    frame = load_screen("게임종료화면.png")
    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle((31, 98, 127, 166), radius=10, fill="#ffefd9")
    _label(draw, 79, 112, "최종 수익금", 16, COCOA)
    # 버튼 옮긴 자리는 모서리 체크무늬로 채움
    buttons = [frame.crop((x, 192, x + 106, 232)) for x in (13, 120)]
    tile = frame.crop((0, 0, 26, 24))
    for y in (192, 216):
        for x in range(0, frame.width, tile.width):
            frame.paste(tile, (x, y))
    with Image.open(ART_DIR / "선택화살표.png") as arrow:
        for index, button in enumerate(buttons):
            x = (22, 130)[index]
            button = button.resize((89, 34), Image.Resampling.LANCZOS)
            mask = Image.new("L", button.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 88, 33), radius=16, fill=255)
            frame.paste(button, (x, 195), mask)
            if index == item:
                frame.paste(arrow, (x - arrow.width, 212 - arrow.height // 2), arrow)
    return frame


@lru_cache
def record_art():
    frame = load_screen("명예의전당화면.png")
    # 원본에 적힌 점수는 같은 줄의 빈칸으로 덮음
    for cy in (108, 135, 162):
        strip = frame.crop((73, cy-7, 74, cy+7))
        frame.paste(strip.resize((133, 14)), (75, cy-7))
    return frame


def render_records(game):
    image = record_art().copy()
    draw = ImageDraw.Draw(image)
    text = partial(_label, draw, color="#482413")

    item = game.record_item
    if game.screen == "record_detail":
        draw.rounded_rectangle((25, 66, 218, 184), radius=10, fill="#fff0d8")
        date, revenue = game.records[item]
        text(120, 89, f"{item+1}위 기록", 18)
        text(120, 116, date, 15)
        text(120, 146, f"{revenue:,}원", 21)
        return image

    if item == -1:
        draw.rounded_rectangle((2, 2, 36, 36), radius=16, outline="#ffbc25", width=3)
    for index in range(RECORD_ROWS):
        cy = 108 + 27 * index
        if index == item:
            draw.rounded_rectangle((25, cy-11, 214, cy+11), radius=10, outline="#a75a13", width=2)
        if index < len(game.records):
            date, revenue = game.records[index]
            amount = f"{revenue:,}원"
        else:
            date = amount = "-"
        text(109, cy, date, 10)
        text(183, cy, amount, 12)
    if game.record_error:
        text(120, 181, game.record_error, 12)
    return image


def _label(draw, x, y, text, size=13, color=CREAM):
    draw.text((x, y), text, font=font(size), fill=color, anchor="mm")


def render(game, now):
    if game.screen == "title":
        return title_frame(game.title_item).copy()
    if game.screen in ("records", "record_detail"):
        return render_records(game)
    if game.screen == "help":
        return render_help(game.help_step)
    if game.screen == "paused":
        return render_paused(game)
    if game.screen == "result":
        return render_result(game)
    return render_round(game, now)


@lru_cache
def help_controls():
    with Image.open(ART_DIR / "게임방법조작법.png") as source:
        return ImageOps.contain(source.convert("RGB"), (240, 31), Image.Resampling.LANCZOS)


def render_help(step):
    # 도움말은 단계별로 시간이 멈춘 게임판을 보여 줌
    demo = Game(screen="playing", selected=1)
    demo.customers.append(Customer(0, [1, 0, 0], 0))
    demo.molds[1] = Mold(("empty", "empty", "choose", "front", "back", "empty")[step])
    elapsed = (0, 0, 0, 3, 6, 6)[step]
    if step == 4:
        demo.molds[1].started = 3
    if step == 5:
        demo.deliver(demo.customers[0], 0, 1, elapsed)
    image = render_round(demo, elapsed)
    draw = ImageDraw.Draw(image)
    label = partial(_label, draw)
    tip = [(83, 51), (73, 58), (83, 64)] if step in (0, 5) else [(110, 98), (118, 108), (124, 98)]
    draw.polygon(tip, fill=CREAM)
    draw.rounded_rectangle((81, 28, 237, 99), radius=11, fill=CREAM)
    title, first, second = HELP_STEPS[step]
    label(159, 42, f"{step+1}/{len(HELP_STEPS)}  {title}", 14, "#954e42")
    label(159, 65, first, 12, INK)
    label(159, 84, second, 12, INK)
    controls = help_controls()
    image.paste(controls, (0, image.height - controls.height))
    return image


@lru_cache
def pause_popup(selected):
    filename = ("일시정지화면_계속하기버튼선택.png" if selected == "resume"
                else "일시정지화면_종료하고점수저장버튼선택.png")
    with Image.open(ART_DIR / filename) as source:
        popup = source.convert("RGBA").resize((216, 193), Image.Resampling.LANCZOS)
    # 글자랑 테두리도 그림에 붙어 있어서 버튼째 옮김
    upper = (46, 98, 170, 132)
    lower = (46, 133, 170, 167)
    finish, resume = popup.crop(upper), popup.crop(lower)
    popup.paste(resume, upper)
    popup.paste(finish, lower)
    return popup.crop((21, 0, 212, 191))


def render_paused(game):
    board = render_round(game, game.paused_at)
    frame = ImageEnhance.Brightness(board).enhance(0.55)
    popup = pause_popup(game.pause_item)
    position = ((frame.width - popup.width) // 2, (frame.height - popup.height) // 2)
    frame.paste(popup, position, popup)
    return frame


def render_result(game):
    image = result_art(game.result_item).copy()
    draw = ImageDraw.Draw(image)
    value = f"{game.revenue:,}원"
    size = 25
    while draw.textlength(value, font=font(size)) > 96:
        size -= 1
    _label(draw, 79, 145, value, size, "#ad301a")
    if game.record_error:
        draw.rounded_rectangle((58, 84, 182, 101), radius=8, fill=INK)
        _label(draw, 120, 92, game.record_error, 13)
    return image


def draw_customer(image, slot, customer, departure, now, fever):
    draw = ImageDraw.Draw(image)
    label = partial(_label, draw)
    cx = (62, 122, 184)[slot]
    if customer:
        mood = customer.mood(now)
        if fever:
            mood = "피버타임기쁜" if mood == "기쁜" else "피버타임기본"
        sprite = customer_sprites(mood)[customer.kind]
    elif departure and now < departure.until:
        mood = "피버타임기쁜" if fever and departure.mood == "기쁜" else departure.mood
        sprite = customer_sprites(mood)[departure.kind]
    else:
        sprite = None
    if sprite is not None:
        image.paste(sprite, (cx - sprite.width // 2, 96 - sprite.height), sprite)
    if customer:
        items = [(flavor, count) for flavor, count in enumerate(customer.remaining) if count]
        bottom = 50 if len(items) == 1 else 34 + 10 * len(items)
        draw.polygon([(cx-4, bottom-1), (cx+3, bottom+4), (cx+6, bottom-1)],
                     fill=PAPER, outline=COCOA)
        draw.rounded_rectangle((cx-22, 32, cx+22, bottom), radius=8, fill=PAPER, outline=COCOA)
        for row, (flavor, count) in enumerate(items):
            cy = 41 if len(items) == 1 else 38 + 10 * row
            paste_filling(image, flavor, 15 if len(items) == 1 else 12, cx-7, cy)
            label(cx+8, cy, f"×{count}", 11, COCOA)
        wait = max(0, math.ceil(customer.arrived + PATIENCE - now))
        timer_x = cx + 26
        dial = (timer_x-9, 69, timer_x+9, 87)
        draw.ellipse(dial, fill=CREAM, outline=COCOA)
        color = "#318a40" if wait > 20 else "#cf9410" if wait > 10 else "#d34830"
        draw.arc(dial, -90, -90 + round(360 * wait / PATIENCE), fill=color, width=3)
        label(timer_x, 78, str(wait), 10, COCOA)


def draw_baking_gauge(draw, left, elapsed, state, burnt_after=BURNT_AFTER):
    gauge = (left+55, 190, left+72, 207)
    draw.ellipse(gauge, fill="#594032", outline=PAPER)
    sweep = min(360, int(360 * elapsed / burnt_after))
    if sweep:
        color = {"raw": "#f4cd8a", "golden": "#ffb72e", "burnt": "#cf4931"}[state]
        draw.arc(gauge, -90, sweep - 90, fill=color, width=4)


@lru_cache
def ready_pastry_glow():
    silhouette = ImageOps.expand(pastry_art().getchannel("A"), border=4, fill=0)
    halo = silhouette.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1.0))
    rim = silhouette.filter(ImageFilter.MaxFilter(3))
    glow = Image.new("RGBA", silhouette.size, "#ff9c26")
    glow.putalpha(halo)
    glow.paste("#ffe699", (0, 0, glow.width, glow.height), rim)
    return glow


def draw_mold(image, slot, mold, selected, now):
    draw = ImageDraw.Draw(image)
    label = partial(_label, draw)
    left = slot * 80
    image.paste(mold_panel(slot, selected, mold.side == "choose"), (left, 132))
    if mold.side == "choose":
        # 팥은 이미 그려져 있어서 다른 맛만 덮어 씀
        if mold.flavor:
            icon_box = (left+32, 193, left+49, 203)
            strip = image.crop((left+31, 193, left+32, 203))
            image.paste(strip.resize((17, 10)), icon_box)
            paste_filling(image, mold.flavor, 13, left+40, 198)
    elif mold.side != "empty":
        elapsed = max(0, now - mold.started)
        turn = min(1, elapsed / 0.4) if mold.side == "back" else 0
        face_time = mold.front_bake_time if mold.side == "back" and turn < 0.5 else elapsed
        threshold = mold.front_ready_after if mold.side == "back" and turn < 0.5 else mold.ready_after
        burn_threshold = mold.front_burnt_after if mold.side == "back" and turn < 0.5 else mold.burnt_after
        pastry = pastry_at(face_time, threshold, burn_threshold)
        # 뒤집을 때 빵만 따로 돌지 않게 틀도 같이 돌림
        box = (left + 2, 146, left + 78, 197)
        insert = image.crop(box)
        x = (insert.width - pastry.width) // 2
        y = 3
        state = mold.doneness(now)
        if state == "golden":
            glow = ready_pastry_glow()
            insert.paste(glow, (x - 4, y - 4), glow)
        insert.paste(pastry, (x, y), pastry)
        if turn >= 0.5:
            insert = ImageOps.mirror(insert)
        if 0 < turn < 1:
            plate = image.crop((left + 19, 201, left + 61, 202))
            image.paste(plate.resize(insert.size), box)
            width = max(2, round(insert.width * abs(math.cos(math.pi * turn))))
            insert = insert.resize((width, insert.height), Image.Resampling.LANCZOS)
        image.paste(insert, (left + (80 - insert.width) // 2, 146))
        draw.rounded_rectangle((left+8, 191, left+69, 206), radius=7, fill=PAPER, outline=COCOA)
        paste_filling(image, mold.flavor, 13, left+17, 198)
        label(left+38, 198, FLAVORS[mold.flavor], 10, COCOA)
        draw_baking_gauge(draw, left, elapsed, state, mold.burnt_after)


def draw_round_header(image, game, now, fever_left):
    draw = ImageDraw.Draw(image)
    label = partial(_label, draw)
    normal = round_background(False)
    if fever_left > 0:
        image.paste(normal.crop((105, 0, 240, 22)), (105, 0))
        draw.rounded_rectangle((45, 3, 95, 16), radius=6, fill="#ffcf47")
        label(70, 10, f"피버 {fever_left}초", 10, COCOA)
    else:
        for index in range(FEVER_COMBO):
            left = 36 if index < game.combo else 68
            image.paste(normal.crop((left, 5, left+16, 18)), (36 + 16*index, 5))
    seconds = max(0, math.ceil(game.opened + OPEN_TIME - now))
    for box, value in (((124, 4, 163, 17), f"{game.revenue:,}원"),
                       ((194, 4, 222, 17), f"{seconds}초")):
        draw.rectangle(box, fill=PAPER)
        label((box[0]+box[2])//2, 11, value, 10, COCOA)


def draw_stock(image, stock):
    art = counter_art()
    draw = ImageDraw.Draw(image)
    for i, count in enumerate(stock):
        left = (50, 97, 145)[i]
        # 원본에 그려진 빵은 비어 있는 첫 칸을 복사해서 가림
        image.paste(art.crop((53, 103, 91, 119)), (left+3, 103))
        if count:
            fish = baking_pastry("golden").resize((27, 16), Image.Resampling.LANCZOS)
            image.paste(fish, (left+9, 103), fish)
        if FLAVORS[i] == "김치":
            draw.rounded_rectangle((left+2, 120, left+43, 130), radius=5, fill=PAPER, outline=COCOA)
            paste_filling(image, i, 9, left+8, 125)
            draw.text((left+15, 125), f"김치 {count}개", font=font(7), fill=COCOA, anchor="lm")
            continue
        draw.rounded_rectangle((left+17, 120, left+41, 129), radius=4, fill=PAPER)
        _label(draw, left+29, 125, f"{FLAVORS[i]} {count}개", 8, COCOA)


def render_round(game, now):
    now -= game.paused_total
    fever_left = math.ceil(game.fever_until - now)
    fever = fever_left > 0
    image = round_background(fever).copy()
    draw_round_header(image, game, now, fever_left)
    by_slot = {c.slot: c for c in game.customers}
    for i, mold in enumerate(game.molds):
        draw_customer(image, i, by_slot.get(i), game.departures.get(i), now, fever)
        draw_mold(image, i, mold, i == game.selected, now)

    draw_stock(image, game.stock)
    return image
