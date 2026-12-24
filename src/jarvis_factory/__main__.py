import uvicorn

from jarvis_factory.config.settings import get_settings


def main() -> None:
    settings = get_settings()

    uvicorn.run(
        "jarvis_factory.api.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
