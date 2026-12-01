import os
import subprocess
import asyncio
import datetime
import urllib.request
from threading import Thread
from flask import Flask
import discord

# Настройки из переменных окружения Render
TOKEN = os.environ.get("DISCORD_TOKEN")
CHANNEL_ID = int(os.environ.get("VOICE_CHANNEL_ID", "0"))
TIMEZONE = datetime.timezone(datetime.timedelta(hours=4))  # UTC+4 (Саратов)
SELF_URL = "https://clock-bot-0e9b.onrender.com"

# Мини-сервер для Health Check
app = Flask(__name__)

@app.route("/", methods=["GET", "HEAD"])
def home():
    return "Бот-часовщик в строю!"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# Права (Intents) бота
intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.members = True

client = discord.Client(intents=intents)

def log(msg: str):
    print(msg, flush=True)

async def keep_alive():
    """Пингует свой внешний адрес каждые 10 минут, чтобы Render не усыплял контейнер"""
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(600)  # 10 минут
        try:
            await asyncio.to_thread(urllib.request.urlopen, SELF_URL, timeout=10)
            log("[Keep-Alive] Пинг выполнен успешно.")
        except Exception as e:
            log(f"[Keep-Alive] Ошибка пинга: {e}")

async def announce_time(hour: int):
    channel = client.get_channel(CHANNEL_ID)
    if not channel or not isinstance(channel, discord.VoiceChannel):
        log(f"[Ошибка] Голосовой канал с ID {CHANNEL_ID} не найден.")
        return

    # 1. Проверяем, есть ли в канале живые участники (не боты)
    humans = [m for m in channel.members if not m.bot]
    if not humans:
        log(f"[{hour:02d}:00] В канале никого нет, остаюсь на месте.")
        return

    # Определяем путь к файлу в папке sounds: 0 часов -> sounds/24.mp3, остальные -> sounds/{hour}.mp3
    file_num = 24 if hour == 0 else hour
    source_mp3 = os.path.join("sounds", f"{file_num}.mp3")
    final_wav = "voice.wav"

    if not os.path.exists(source_mp3):
        log(f"[Ошибка] Аудиофайл {source_mp3} не найден!")
        return

    log(f"[{hour:02d}:00] В канале {len(humans)} чел. Готовлю {source_mp3}...")

    # Конвертируем MP3 в чистый формат Discord (48000 Гц, стерео)
    subprocess.run([
        "ffmpeg", "-y", "-i", source_mp3,
        "-ac", "2", "-ar", "48000", final_wav
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    vc = None
    try:
        # 2. Заходим в голосовой канал
        vc = await channel.connect(timeout=15.0, reconnect=False)

        # 3. Ждём полного установления голосового соединения
        wait_attempts = 0
        while not vc.is_connected() and wait_attempts < 30:
            await asyncio.sleep(0.2)
            wait_attempts += 1

        # Пауза 1.5 сек, чтобы Discord прогрузил звук и не обрезал начало записи
        await asyncio.sleep(1.5)

        # 4. Воспроизводим запись
        play_done = asyncio.Event()

        def after_playing(error):
            if error:
                log(f"[Ошибка воспроизведения]: {error}")
            client.loop.call_soon_threadsafe(play_done.set)

        vc.play(discord.FFmpegPCMAudio(final_wav), after=after_playing)
        await asyncio.wait_for(play_done.wait(), timeout=30.0)

        await asyncio.sleep(1.0)
        log(f"[{hour:02d}:00] Запись {source_mp3} успешно воспроизведена.")

    except Exception as e:
        log(f"[{hour:02d}:00] Сбой во время работы в канале: {e}")

    finally:
        # 5. Гарантированно выходим из канала
        if vc and vc.is_connected():
            await vc.disconnect(force=True)
            log(f"[{hour:02d}:00] Вышел из канала.")

async def clock_scheduler():
    await client.wait_until_ready()
    log("Планировщик часов запущен.")

    # Основной цикл ожидания каждого ровного часа
    while not client.is_closed():
        now = datetime.datetime.now(TIMEZONE)
        next_hour = (now + datetime.timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        sleep_seconds = (next_hour - now).total_seconds()
        
        log(f"Следующая проверка в {next_hour.strftime('%H:%M:%S')} (через {int(sleep_seconds)} сек.)")
        await asyncio.sleep(sleep_seconds)
        
        current_time = datetime.datetime.now(TIMEZONE)
        await announce_time(current_time.hour)
        await asyncio.sleep(5)

@client.event
async def on_ready():
    log(f"Бот {client.user} подключён к Discord!")
    if not getattr(client, "scheduler_started", False):
        client.scheduler_started = True
        client.loop.create_task(clock_scheduler())
        client.loop.create_task(keep_alive())

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()
    client.run(TOKEN)

