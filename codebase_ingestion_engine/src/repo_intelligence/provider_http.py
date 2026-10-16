"""HTTPS transport pinned to public addresses, with original TLS identity."""
import ipaddress
import socket
import httpx

class PublicProviderTransport(httpx.HTTPTransport):
    def handle_request(self, request):
        from .ai_config import ConfigurationError
        hostname=request.url.host
        if request.url.scheme!='https' or request.url.port not in {None,443}:
            raise ConfigurationError('Providers require public HTTPS endpoints.')
        try: addresses=sorted({item[4][0] for item in socket.getaddrinfo(hostname,443,type=socket.SOCK_STREAM)},key=lambda address:(ipaddress.ip_address(address).version!=4,address))
        except OSError: raise ConfigurationError('The provider hostname could not be resolved.') from None
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ConfigurationError('Provider endpoints must resolve to public addresses.')
        # Pin the actual connection; a second DNS lookup must not switch to a private IP.
        pinned=httpx.Request(request.method,request.url.copy_with(host=addresses[0]),
            headers=request.headers,stream=request.stream,
            extensions={**request.extensions,'sni_hostname':hostname})
        return super().handle_request(pinned)
