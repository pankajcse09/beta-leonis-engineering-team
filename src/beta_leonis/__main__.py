import uvicorn

from beta_leonis.config.settings import get_settings


def main() -> None:
    settings = get_settings()

    uvicorn.run(
        "beta_leonis.api.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
