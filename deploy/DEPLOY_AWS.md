# Despliegue de HoraFácil en AWS

Arquitectura:

```
Usuario ──HTTPS──► EC2 (Ubuntu) : Nginx ──► Gunicorn ──► Django
                                                     │
                                                     ▼
                                       Amazon RDS for MySQL (privada)
```

- **EC2**: servidor Ubuntu 24.04 con Nginx + Gunicorn.
- **RDS MySQL 8**: base de datos administrada (copias automáticas).
- Archivos estáticos (CSS/JS): los sirve Nginx desde `staticfiles/`.

---

## 1. Crear la base de datos (Amazon RDS)

1. Consola AWS → **RDS** → *Create database*.
2. Motor **MySQL 8.0**, plantilla *Free tier* (o *Production*).
3. Identificador: `horafacil-db`. Usuario maestro: `admin` y una contraseña segura.
4. Instancia `db.t3.micro` / `db.t4g.micro`, 20 GB.
5. **Public access: No**. Crea un *security group* nuevo, por ejemplo `horafacil-rds-sg`.
6. En *Additional configuration* → *Initial database name*: `horafacil`.
7. Al terminar, copia el **endpoint** (ej. `horafacil-db.xxxx.us-east-1.rds.amazonaws.com`).

## 2. Crear el servidor (EC2)

1. **EC2** → *Launch instance* → **Ubuntu Server 24.04 LTS**, tipo `t3.micro` o `t2.micro`.
2. Crea o elige un *key pair* (.pem) para conectarte por SSH.
3. Security group `horafacil-web-sg` con reglas de entrada:
   - SSH (22) solo desde **tu IP**
   - HTTP (80) y HTTPS (443) desde `0.0.0.0/0`
4. (Recomendado) Asigna una **Elastic IP** a la instancia.
5. Vuelve al security group de RDS (`horafacil-rds-sg`) y agrega una regla de entrada:
   **MySQL/Aurora (3306)** con origen = `horafacil-web-sg`. Así solo el EC2 puede llegar a la BD.

## 3. Preparar el servidor

```bash
ssh -i tu-llave.pem ubuntu@TU_IP_ELASTICA

sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-venv python3-pip nginx git mysql-client
```

Prueba la conexión a RDS:

```bash
mysql -h TU_ENDPOINT_RDS -u admin -p
```

Dentro de MySQL crea un usuario propio para la aplicación (mejor que usar `admin`):

```sql
CREATE DATABASE IF NOT EXISTS horafacil CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'horafacil'@'%' IDENTIFIED BY 'UNA_CLAVE_SEGURA';
GRANT ALL PRIVILEGES ON horafacil.* TO 'horafacil'@'%';
FLUSH PRIVILEGES;
EXIT;
```

## 4. Subir el código e instalar

```bash
cd /home/ubuntu
git clone https://github.com/TU_USUARIO/HoraFacil.git   # o súbelo con scp
cd HoraFacil
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
nano .env
```

Valores de `.env` en producción:

```ini
DJANGO_SECRET_KEY=<genera una con el comando de abajo>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=TU_IP_ELASTICA,tudominio.cl,www.tudominio.cl
DJANGO_CSRF_TRUSTED_ORIGINS=http://TU_IP_ELASTICA,https://tudominio.cl,https://www.tudominio.cl
DJANGO_SECURE_COOKIES=False
TIME_ZONE=America/Santiago
DB_ENGINE=mysql
DB_NAME=horafacil
DB_USER=horafacil
DB_PASSWORD=UNA_CLAVE_SEGURA
DB_HOST=TU_ENDPOINT_RDS
DB_PORT=3306
```

Generar la `SECRET_KEY`:

```bash
.venv/bin/python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
```

Migrar, crear al administrador y recolectar estáticos:

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser        # será el jefe/administrador
.venv/bin/python manage.py collectstatic --noinput
# Opcional, solo para una demo: .venv/bin/python manage.py cargar_demo
```

> El superusuario entra automáticamente al **Panel de administración**. Desde ahí crea los barberos.

## 5. Gunicorn como servicio

```bash
sudo cp deploy/gunicorn.service /etc/systemd/system/horafacil.service
sudo systemctl daemon-reload
sudo systemctl enable --now horafacil
sudo systemctl status horafacil
```

Para que Nginx (usuario `www-data`) pueda leer `staticfiles/` dentro de `/home/ubuntu`:

```bash
chmod 755 /home/ubuntu
```

## 6. Nginx

```bash
sudo cp deploy/nginx_horafacil.conf /etc/nginx/sites-available/horafacil
sudo nano /etc/nginx/sites-available/horafacil     # reemplaza TU_DOMINIO_O_IP
sudo ln -s /etc/nginx/sites-available/horafacil /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl restart nginx
```

Abre `http://TU_IP_ELASTICA` en el navegador. 🎉

## 7. HTTPS (cuando tengas dominio)

1. En tu proveedor de dominio (o **Route 53**) crea un registro **A** que apunte a la Elastic IP.
2. Instala el certificado gratuito de Let's Encrypt:

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d tudominio.cl -d www.tudominio.cl
```

3. En `.env` pon `DJANGO_SECURE_COOKIES=True` y reinicia: `sudo systemctl restart horafacil`.

## 8. Actualizar la aplicación

```bash
cd /home/ubuntu/HoraFacil
bash deploy/actualizar.sh
```

## Solución de problemas

| Síntoma | Revisa |
|---|---|
| 502 Bad Gateway | `sudo journalctl -u horafacil -n 50` (error de Django/Gunicorn) |
| `Can't connect to MySQL server` | Regla 3306 del security group de RDS y `DB_HOST` |
| 400 Bad Request | Falta el host en `DJANGO_ALLOWED_HOSTS` |
| CSRF verification failed | Falta el origen (con `http://` o `https://`) en `DJANGO_CSRF_TRUSTED_ORIGINS` |
| Sitio sin estilos | `collectstatic` y permisos de `/home/ubuntu` (`chmod 755`) |
