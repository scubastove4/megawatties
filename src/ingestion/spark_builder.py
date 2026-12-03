from pyspark.sql import SparkSession
import logging


spark: SparkSession | None = None

DEFAULT_TIMEZONE = "UTC"
DEFAULT_ANSI_ENABLED = "true"
DEFAULT_CONFIG = {
    "spark.sql.session.timezone": DEFAULT_TIMEZONE,
    "spark.sql.ansi.enabled": DEFAULT_ANSI_ENABLED,
}


def build_spark_session(logger: logging.Logger, app_name: str, local: bool = False) -> None:
    global spark
    if spark is not None:
        logger.info("Spark session already built")
        return None
    builder = SparkSession.builder.appName(app_name)
    if local:
        builder.config("spark.master", "local[*]")
    spark = builder.getOrCreate()
    for key, value in DEFAULT_CONFIG.items():
        spark.conf.set(key, value)
    logger.info("Spark session built with app name %s", app_name)
    return None


def close_spark_session(logger: logging.Logger) -> None:
    global spark
    if spark is None:
        logger.info("Spark session already closed")
        return None
    spark.stop()
    logger.info("Spark session closed")
    spark = None
    return None


def get_spark_session(logger: logging.Logger) -> SparkSession:
    global spark
    if spark is None:
        logger.error("Spark session not built")
        raise RuntimeError("Spark session not built")
    return spark
