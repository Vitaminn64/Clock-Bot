import os
import subprocess
import asyncio
import datetime
from threading import Thread
from flask import Flask
import discord

# Настройки из переменных окружения Render
TOKEN = os.environ.get("DISCORD_TOKEN")
CHANNEL_ID = int(os.environ.get("VOICE_CHANNEL_ID", "0"))
TIMEZONE = datetime.timezone(datetime.timedelta(hours=4))  # UTC+4 (Саратов)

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

def get_time_phrase(hour: int) -> str:
    if hour == 0:
        return "Полночь. Ноль часов."
    if hour in (1, 21):
        word = "час"
    elif hour in (2, 3, 4, 22, 23):
        word = "часа"
    else:
        word = "часов"
    return f"Точное время: {hour} {word} ровно."

async def announce_time(hour: int, force: bool = False):
    channel = client.get_channel(CHANNEL_ID)
    if not channel or not isinstance(channel, discord.VoiceChannel):
        log(f"[Ошибка] Голосовой канал с ID {CHANNEL_ID} не найден.")
        return

    # 1. Проверяем, есть ли в канале живые участники (не боты)
    humans = [m for m in channel.members if not m.bot]
    if not humans and not force:
        log(f"[{hour:02d}:00] В канале никого нет, остаюсь на месте.")
        return

    log(f"[{hour:02d}:00] В канале {len(humans)} чел. Подключаюсь...")

    # Генерируем мужской голос локально через espeak-ng (-v ru -p 35 -s 135)
    phrase = get_time_phrase(hour)
    raw_wav = "raw.wav"
    final_wav = "voice.wav"

    subprocess.run([
        "espeak-ng", "-v", "ru", "-p", "35", "-s", "135", "-w", raw_wav, phrase
    ], check=True)

    # Конвертируем в стандарт Discord (48000 Гц, стерео, громкость +6дБ)
    subprocess.run([
        "ffmpeg", "-y", "-i", raw_wav,
        "-af", "volume=6dB", "-ac", "2", "-ar", "48000", final_wav
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    file_size = os.path.getsize(final_wav) if os.path.exists(final_wav) else 0
    log(f"[{hour:02d}:00] Аудиофайл готов ({file_size} байт).")

    vc = None
    try:
        # 2. Заходим в голосовой канал
        vc = await channel.connect(timeout=15.0, reconnect=False)

        # 3. Ждём полного установления голосового соединения
        wait_attempts = 0
        while not vc.is_connected() and wait_attempts < 30:
            await asyncio.sleep(0.2)
            wait_attempts += 1

        # Пауза 2.0 сек для завершения шифрования
        await asyncio.sleep(2.0)

        # 4. Произносим фразу
        play_done = asyncio.Event()

        def after_playing(error):
            if error:
                log(f"[Ошибка воспроизведения]: {error}")
            client.loop.call_soon_threadsafe(play_done.set)

        vc.play(discord.FFmpegPCMAudio(final_wav), after=after_playing)
        await asyncio.wait_for(play_done.wait(), timeout=20.0)

        await asyncio.sleep(1.0)
        log(f"[{hour:02d}:00] Фраза «{phrase}» успешно озвучена.")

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
    
    # Тестовый заход через 3 секунды после запуска бота
    await asyncio.sleep(3)
    now_test = datetime.datetime.now(TIMEZONE)
    log("Запускаю тестовую проверку звука...")
    await announce_time(now_test.hour, force=True)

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

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()
    client.run(TOKEN)
