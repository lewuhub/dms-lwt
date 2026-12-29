from flask import Flask, jsonify
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _payload(status: int, code: str, message: str):
    return jsonify(error={"code": code, "message": message}), status


def init_app(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def api_error(e):
        return _payload(e.status, e.code, e.message)

    @app.errorhandler(HTTPException)
    def http_error(e):
        return _payload(e.code, e.name.lower().replace(" ", "_"), e.description)

    @app.errorhandler(IntegrityError)
    def integrity_error(e):
        app.logger.info("Vi phạm ràng buộc dữ liệu: %s", e.orig)
        return _payload(409, "conflict", "Dữ liệu bị trùng hoặc tham chiếu không hợp lệ")

    @app.errorhandler(Exception)
    def unexpected(e):
        app.logger.exception("Lỗi chưa xử lý")
        return _payload(500, "internal_error", "Lỗi hệ thống")
