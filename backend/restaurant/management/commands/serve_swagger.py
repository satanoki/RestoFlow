import ssl
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.wsgi import get_wsgi_application


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Command(BaseCommand):
    help = "Serve the isolated local Swagger demo over TLS on localhost:8443."

    def add_arguments(self, parser):
        parser.add_argument("--cert", required=True)
        parser.add_argument("--key", required=True)

    def handle(self, *args, cert, key, **options):
        if settings.SETTINGS_MODULE != "restoflow.settings_swagger_local":
            raise CommandError("Use restoflow.settings_swagger_local with the isolated demo database.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        try:
            context.load_cert_chain(cert, key)
        except (OSError, ssl.SSLError) as error:
            raise CommandError(f"Unable to load the localhost TLS certificate: {error}") from error
        app = get_wsgi_application()

        def secure_app(environ, start_response):
            environ["wsgi.url_scheme"] = "https"
            return app(environ, start_response)

        with make_server("127.0.0.1", 8443, secure_app, server_class=LocalServer) as server:
            # Set the scheme only for requests received over this TLS socket.
            server.socket = context.wrap_socket(server.socket, server_side=True)
            self.stdout.write("Swagger demo: https://localhost:8443/docs/")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
