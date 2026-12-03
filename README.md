# 📊 Analizador Fundamental Móvil — Bolsa Argentina (BYMA) & CEDEARs

Web App móvil 100% en Python construida con **Streamlit** para analizar empresas argentinas (BYMA / ADRs) y CEDEARs de EE.UU. desde el celular, compararlas contra los líderes de su sector, leer noticias recientes en español, aprender a interpretar cada indicador y descargar el informe completo en PDF.

> **Seguridad:** Esta carpeta está 100% aislada y **no contiene credenciales, claves ni datos personales de cartera**. Es segura para subir directamente a GitHub y publicar gratis en Streamlit Community Cloud.

---

## 🚀 Cómo probarla ahora mismo en tu PC (y en el WiFi de casa)

Desde PowerShell dentro de la carpeta `App_Fundamental_Movil`:

```powershell
py -m streamlit run app.py
```

Streamlit te mostrará dos direcciones:
- **Local URL:** `http://localhost:8501` (para abrir en tu PC)
- **Network URL:** `http://192.168.x.x:8501` (si tu hijo abre esa dirección en el celular conectado al mismo WiFi, ya la puede probar al instante).

---

## ☁️ Cómo publicarla GRATIS en la nube (para usarla con 4G desde cualquier lugar)

En **3 minutos** queda online las 24 horas sin tener tu PC prendida:

1. **Subir la carpeta `App_Fundamental_Movil` a GitHub:**
   - Entrá a [github.com](https://github.com) → botón **"New repository"** (ej. `analizador-fundamental-ar`).
   - Subí los archivos que están **únicamente** dentro de `App_Fundamental_Movil`:
     - `app.py`
     - `motor_fundamental.py`
     - `requirements.txt`
     - `.streamlit/config.toml`
     - `.gitignore`
2. **Desplegar en Streamlit Community Cloud (Gratis):**
   - Entrá a [share.streamlit.io](https://share.streamlit.io) e iniciá sesión con tu cuenta de GitHub.
   - Tocá **"Create app"** → **"Deploy a public app from GitHub"** (o privada si preferís).
   - Seleccioná el repositorio `analizador-fundamental-ar`, rama `main` y archivo principal `app.py`.
   - Tocá **Deploy!** En ~1 minuto te entrega el link permanente (ej. `https://analizador-fundamental-ar.streamlit.app`).
3. **Instalarla como ícono de App en el celular de tu hijo:**
   - **Android (Chrome):** abrir el link → menú `⋮` (arriba a la derecha) → **"Agregar a la pantalla principal"** → *"Instalar"*.
   - **iPhone (Safari):** abrir el link → botón **Compartir** (cuadrado con flecha hacia arriba) → **"Agregar a inicio"**.

¡Listo! Le queda un ícono directo en su pantalla como cualquier app del celular.
