import sounddevice as sd
from scipy.io.wavfile import write
import numpy as np
import os
from faster_whisper import WhisperModel
from pathlib import Path
import comtypes.client
import threading
import time
import re

SAMPLE_RATE = 16000
CHANNELS = 1

lock = threading.Lock()

# Initialize Windows Speech API
speaker = comtypes.client.CreateObject("SAPI.SpVoice")

# Set speech rate and volume
speaker.Rate = 0
speaker.Volume = 100


def loading_model(model_size="base"):

    print("\nChecking Whisper model...")

    # Get actual project root (app.py is in the root)
    project_root = Path(__file__).resolve().parent

    # Model cache directory
    model_dir = project_root / "models" / "whisper"

    model_dir.mkdir(parents=True, exist_ok=True)

    try:

        print("Checking for existing local model...")

        # First attempt: Load from existing cache WITHOUT downloading
        model = WhisperModel(
            model_size,
            device="cpu",
            compute_type="int8",
            download_root=str(model_dir),
            local_files_only=True
        )

        print("Existing Whisper model loaded successfully!")

    except Exception as error:

        print("Existing model not found or could not be loaded.")
        print("Downloading Whisper model...")

        # Second attempt: Download model if unavailable
        model = WhisperModel(
            model_size,
            device="cpu",
            compute_type="int8",
            download_root=str(model_dir),
            local_files_only=False
        )

        print("Whisper model downloaded and loaded successfully!")

    return model


# Load model only once when application starts
load_model = loading_model()


def record_audio(duration=7, filename="recordings/input.wav"):
    """
    Record audio from the microphone and save it as a WAV file.
    """

    os.makedirs(os.path.dirname(filename), exist_ok=True)

    print(f"\nRecording for {duration} seconds...")
    print("Speak now!")

    audio = sd.rec( int(duration * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32")
    sd.wait()

    # Save recorded audio
    write(filename, SAMPLE_RATE, audio)

    print("Recording completed.")

    return filename
    

def transcribe_audio(audio_file):

    # Transcribe audio
    print("\nConverting speech to text...")

    segments, info = load_model.transcribe(
        audio_file,
        language="en",
        beam_size=5,
        vad_filter=True
    )

    recognized_text = " ".join(
        segment.text.strip() for segment in segments
    )

    return recognized_text


def speak(text):

    if not text or not text.strip():
        return

    with lock:
        try:
            print("Speaking:", text)

            # Synchronous speech output
            speaker.Speak(text, 0)

        except Exception as error:
            print("TTS Error:", error)



from collections import deque


def listen_for_utterance(start_timeout=None, silence_duration=6.0):

    SAMPLE_RATE = 16000
    BLOCK_SIZE = 480

    PRE_ROLL_BLOCKS = 15

    audio_frames = []
    pre_roll = deque(maxlen=PRE_ROLL_BLOCKS)

    speech_started = False
    silence_start = None
    speech_start = None

    start_time = time.monotonic()

    # Adaptive threshold settings
    SILENCE_THRESHOLD = 0.003

    print("\nListening...")

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=BLOCK_SIZE
    ) as stream:

        while True:

            audio, overflowed = stream.read(BLOCK_SIZE)

            rms = np.sqrt(np.mean(audio ** 2))
            current_time = time.monotonic()

            if not speech_started:

                pre_roll.append(audio.copy())

                if rms > SILENCE_THRESHOLD:

                    speech_started = True
                    speech_start = current_time

                    print("Speech detected!")

                    audio_frames.extend(list(pre_roll))
                    pre_roll.clear()

                else:

                    if (
                        start_timeout is not None
                        and current_time - start_time >= start_timeout
                    ):

                        print("No speech detected. Returning timeout.")

                        return None

            else:

                audio_frames.append(audio.copy())

                if rms < SILENCE_THRESHOLD:

                    if silence_start is None:
                        silence_start = current_time

                    elif current_time - silence_start >= silence_duration:

                        speech_length = current_time - speech_start

                        if speech_length < 0.5:

                            print("Ignoring short audio.")

                            audio_frames.clear()
                            pre_roll.clear()

                            speech_started = False
                            silence_start = None
                            speech_start = None

                            continue

                        print("Speech completed.")

                        break

                else:

                    silence_start = None

    recorded_audio = np.concatenate(audio_frames).flatten()

    return recorded_audio

def main():

    print("===================================")
    print("     LOCAL VOICE ASSISTANT")
    print("===================================")

    WAKE_WORD = "hello"

    EXIT_COMMANDS = [
        "exit",
        "stop assistant",
        "shutdown",
        "quit"
    ]

    assistant_active = False

    while True:

        # =================================
        # STANDBY MODE
        # =================================

        if not assistant_active:

            print("\nWaiting for wake word: HELLO")

            audio = listen_for_utterance(
                start_timeout=None,
                silence_duration=2
            )

            if audio is None:
                continue

            recognized_text = transcribe_audio(audio).lower()

            print("Recognized:", recognized_text)

            cleaned_text = re.sub(r"[^\w\s]", "", recognized_text.lower())
            words = cleaned_text.split()

            if WAKE_WORD in words:

                print("\nAssistant activated!")

                speak("Hello! I'm listening.")

                assistant_active = True

            continue

        # =================================
        # ACTIVE CONVERSATION MODE
        # =================================

        print("\nAssistant active. Speak whenever you're ready.")

        audio = listen_for_utterance(start_timeout=600)

        # 10 minutes without a new command
        if audio is None:

            print("\n10 minutes of inactivity.")

            speak("Returning to standby mode.")

            assistant_active = False

            continue

        # =================================
        # TRANSCRIBE COMPLETE SENTENCE
        # =================================

        recognized_text = transcribe_audio(audio).strip()

        print("\nYou said:", recognized_text)

        if not recognized_text:
            continue

        # =================================
        # EXIT COMMANDS
        # =================================

        if any(
            command in recognized_text.lower()
            for command in EXIT_COMMANDS
        ):

            speak("Goodbye! Shutting down.")

            print("Assistant stopped.")

            break

        # =================================
        # ASSISTANT RESPONSE
        # =================================

        speak(recognized_text)


if __name__ == "__main__":
    main()
