import os

from dotenv import load_dotenv
from flask import Flask, render_template

load_dotenv()

from db import get_connection  # noqa: E402


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]

    from auth import csrf_token, validate_session
    from routes.auth import bp as auth_bp
    from routes.admin import bp as admin_bp
    from routes.businesses import bp as businesses_bp
    from routes.favorites import bp as favorites_bp
    from routes.items import bp as items_bp
    from routes.listings import bp as listings_bp
    from routes.owner_listings import bp as owner_listings_bp
    from routes.reservations import bp as reservations_bp
    from routes.reviews import bp as reviews_bp
    from routes.savings import bp as savings_bp
    from routes.slots import bp as slots_bp

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.before_request(validate_session)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(businesses_bp)
    app.register_blueprint(favorites_bp)
    app.register_blueprint(items_bp)
    app.register_blueprint(listings_bp)
    app.register_blueprint(owner_listings_bp)
    app.register_blueprint(reservations_bp)
    app.register_blueprint(reviews_bp)
    app.register_blueprint(savings_bp)
    app.register_blueprint(slots_bp)
    # Everyone adds their own blueprint line above (e.g. users, reviews, favorites)

    @app.route("/")
    def index():
        connection = get_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION() AS version")
            row = cursor.fetchone()
        connection.close()
        return render_template("index.html", version=row["version"])

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
