FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PISTAKY_HOST=0.0.0.0 PISTAKY_DATA=/data PISTAKY_STORAGE=sqlite
WORKDIR /app
COPY pistaky ./pistaky
COPY main.py manage.py ./
RUN useradd --system --create-home pistaky && mkdir /data && chown pistaky /data
USER pistaky
VOLUME /data
EXPOSE 8000 8001
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=4)"
CMD sh -c 'printf "OWN01\nOwner\n" | python manage.py create-owner --password "$PISTAKY_OWNER_PASSWORD" || true; printf "Cashier\nCSH01\nCashier\n" | python manage.py create-staff --password "$PISTAKY_CASHIER_PIN" || true; printf "Server\nSRV01\nServer\n" | python manage.py create-staff --password "1111" || true; python main.py'
