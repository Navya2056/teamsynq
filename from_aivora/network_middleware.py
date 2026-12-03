    import ipaddress
    try:
        exposed = not ipaddress.ip_address(settings.HOST).is_loopback
    except ValueError:
        exposed = settings.HOST not in ("localhost",)

    if exposed:
        @app.middleware("http")
        async def require_network_token(request: Request, call_next):
            if request.url.path == "/health":
                return await call_next(request)
