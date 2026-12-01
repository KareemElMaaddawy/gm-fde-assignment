from livekit.agents import cli

from receptionist.voice.worker import build_server

if __name__ == "__main__":
    cli.run_app(build_server())
