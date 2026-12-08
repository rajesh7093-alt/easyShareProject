# TripShare — MongoDB edition

TripShare is a private shared photo/video gallery for trips, college events, weddings and celebrations.

## Requirements
- Python 3.7+
- MongoDB local server **or** a MongoDB Atlas cluster
- pip

## 1. Create and activate a virtual environment (Windows PowerShell)

```powershell
py -3.7 -m venv .venv
.venv\Scripts\Activate.ps1
```

## 2. Install packages

```powershell
python -m pip install --upgrade pip==24.0
python -m pip install -r requirements.txt
```

## 3. Configure MongoDB

Copy `.env.example` to `.env`.

For a local MongoDB server, set:

```env
MONGODB_URI=mongodb://localhost:27017/tripshare
SECRET_KEY=put-a-long-random-secret-here
```

For MongoDB Atlas, create a free cluster at https://www.mongodb.com/atlas, create a database user, allow your current IP in Network Access, then copy the Python connection string into `.env` and replace the username, password and cluster host:

```env
MONGODB_URI=mongodb+srv://USERNAME:PASSWORD@YOUR-CLUSTER.mongodb.net/tripshare?retryWrites=true&w=majority
SECRET_KEY=put-a-long-random-secret-here
```

If your MongoDB password contains special characters, URL-encode them before putting the password in the URI.

## 4. Run

```powershell
python app.py
```

Open http://127.0.0.1:5000.

## MongoDB collections
The app creates collections as data is saved:
- `users`
- `containers`
- `memberships`
- `join_requests`
- `media`
- `comments`
- `reactions`
- `activities`
- `notifications`

The database name is `tripshare` when using the example connection string. Uploaded photo/video files remain in the local `uploads/` directory; MongoDB stores their metadata and relationships, not the binary files.

## Important migration note
This version uses MongoDB instead of the previous SQLite database. Existing SQLite users, containers and metadata are **not automatically migrated**. The old `tripshare.db` file is not deleted. Existing uploaded files remain in `uploads/`, but old SQLite media records will not appear until migrated.

## Development notes
- This is a development MVP, not production-ready.
- Local uploads are stored on the machine running Flask. For deployment, use private object storage and secure access controls.
- Use HTTPS, a strong `SECRET_KEY`, backups, storage quotas and a production WSGI server before real-world use.
- Browser offline upload retry works while the site is open; it is not guaranteed to continue after the browser is closed.
- MongoDB Atlas free-tier availability and storage limits can change. Media files are not stored in Atlas in this starter.
