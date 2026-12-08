
import os
import uuid
import zipfile
import io
from datetime import datetime

from bson import ObjectId
from dotenv import load_dotenv

BASE = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE, ".env"))

from flask import (
    Flask, render_template, redirect, url_for, request,
    flash, abort, jsonify, send_file, send_from_directory
)
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)
from flask_wtf import FlaskForm, CSRFProtect
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Length, Email, EqualTo
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from mongoengine import (
    Document,
    StringField as MString,
    EmailField,
    DateTimeField,
    BooleanField,
    IntField,
    ReferenceField,
    connect
)

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

UPLOAD_DIR = os.path.join(BASE, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)

app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY"),
    MAX_CONTENT_LENGTH=250 * 1024 * 1024,
    UPLOAD_DIR=UPLOAD_DIR
)

MONGODB_URI = os.environ.get("MONGODB_URI", "").strip()

if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is missing from .env")

if not MONGODB_URI:
    raise RuntimeError("MONGODB_URI is missing from .env")

# --------------------------------------------------
# MONGODB ATLAS CONNECTION
# --------------------------------------------------

connect(
    host=MONGODB_URI,
    alias="default",
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000
)

from mongoengine.connection import get_db

try:
    get_db().command("ping")
    print("SUCCESS: MongoDB Connected!")

except Exception as exc:
    raise RuntimeError(
        "MongoDB connection failed. Check your username, password, "
        "connection URL and Atlas Network Access settings."
    ) from exc

# --------------------------------------------------
# FLASK EXTENSIONS
# --------------------------------------------------

csrf = CSRFProtect(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"

ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif",
    ".mp4", ".mov", ".webm", ".m4v"
}

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".webm", ".m4v"
}

# --------------------------------------------------
# DATABASE MODELS
# --------------------------------------------------

class User(UserMixin, Document):
    name = MString(required=True, max_length=80)
    email = EmailField(required=True, unique=True)
    password_hash = MString(required=True)
    profile_photo = MString()
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {"collection": "users"}

    def set_password(self, value):
        self.password_hash = generate_password_hash(value)

    def check_password(self, value):
        return check_password_hash(self.password_hash, value)

    def get_id(self):
        return str(self.id)


class Container(Document):
    name = MString(required=True, max_length=120)
    cover_media_id = MString()

    invite_token = MString(
        required=True,
        unique=True,
        default=lambda: uuid.uuid4().hex
    )

    invite_enabled = BooleanField(default=True)
    is_closed = BooleanField(default=False)
    owner = ReferenceField(User, null=True)
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {"collection": "containers"}

    @property
    def owner_id(self):
        return str(self.owner.id) if self.owner else None

    @property
    def memberships(self):
        return Membership.objects(container=self).order_by("joined_at")

    @property
    def media(self):
        return Media.objects(container=self)


class Membership(Document):
    container = ReferenceField(Container, required=True)
    user = ReferenceField(User, required=True)
    joined_at = DateTimeField(default=datetime.utcnow)

    meta = {
        "collection": "memberships",
        "indexes": [
            {
                "fields": ["container", "user"],
                "unique": True
            }
        ]
    }

    @property
    def user_id(self):
        return str(self.user.id)


class JoinRequest(Document):
    container = ReferenceField(Container, required=True)
    user = ReferenceField(User, required=True)
    status = MString(default="pending")
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {
        "collection": "join_requests",
        "indexes": [
            {
                "fields": ["container", "user"],
                "unique": True
            }
        ]
    }


class Media(Document):
    container = ReferenceField(Container, required=True)
    uploader = ReferenceField(User, required=True)

    stored_name = MString(required=True)
    original_name = MString(required=True)
    media_type = MString(required=True)

    file_size = IntField(default=0)
    captured_at = DateTimeField()
    uploaded_at = DateTimeField(default=datetime.utcnow)

    meta = {"collection": "media"}

    @property
    def uploader_id(self):
        return str(self.uploader.id)

    @property
    def comments(self):
        return Comment.objects(media=self).order_by("created_at")

    @property
    def reactions(self):
        return Reaction.objects(media=self)


class Comment(Document):
    media = ReferenceField(Media, required=True)
    user = ReferenceField(User, required=True)
    body = MString(required=True, max_length=1500)

    created_at = DateTimeField(default=datetime.utcnow)
    updated_at = DateTimeField()

    meta = {"collection": "comments"}

    @property
    def user_id(self):
        return str(self.user.id)

    @property
    def media_id(self):
        return str(self.media.id)


class Reaction(Document):
    media = ReferenceField(Media, required=True)
    user = ReferenceField(User, required=True)
    emoji = MString(required=True)
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {
        "collection": "reactions",
        "indexes": [
            {
                "fields": ["media", "user", "emoji"],
                "unique": True
            }
        ]
    }


class Activity(Document):
    container = ReferenceField(Container, required=True)
    actor = ReferenceField(User, null=True)
    action = MString(required=True)
    detail = MString(default="")
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {"collection": "activities"}


class Notification(Document):
    user = ReferenceField(User, required=True)
    container = ReferenceField(Container, null=True)
    message = MString(required=True)
    is_read = BooleanField(default=False)
    created_at = DateTimeField(default=datetime.utcnow)

    meta = {"collection": "notifications"}


# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def log_activity(container, action, detail=""):
    actor = (
        current_user._get_current_object()
        if current_user.is_authenticated else None
    )

    Activity(
        container=container,
        actor=actor,
        action=action,
        detail=detail
    ).save()


def notify_members(container, message, exclude_user_id=None):
    for membership in Membership.objects(container=container):
        if str(membership.user.id) != str(exclude_user_id):
            Notification(
                user=membership.user,
                container=container,
                message=message
            ).save()


def is_member(container, user_id=None):
    uid = str(user_id or current_user.id)

    return Membership.objects(
        container=container,
        user=ObjectId(uid)
    ).first() is not None


def can_access(container):
    return current_user.is_authenticated and (
        (
            container.owner
            and container.owner.id == current_user.id
        )
        or is_member(container)
    )


def owner_required(container):
    if not container.owner or container.owner.id != current_user.id:
        abort(403)


def member_required(container):
    if not can_access(container):
        abort(403)


def media_access(media):
    member_required(media.container)
    return media.container


def get_doc(cls, doc_id):
    try:
        return cls.objects.get(id=ObjectId(str(doc_id)))
    except Exception:
        return None


def first_or_404(queryset):
    result = queryset.first()

    if result is None:
        abort(404)

    return result


# --------------------------------------------------
# LOGIN MANAGER
# --------------------------------------------------

@login_manager.user_loader
def load_user(user_id):
    return get_doc(User, user_id)


# --------------------------------------------------
# FORMS
# --------------------------------------------------

class RegisterForm(FlaskForm):
    name = StringField(
        "Name",
        validators=[DataRequired(), Length(min=2, max=80)]
    )

    email = StringField(
        "Email",
        validators=[DataRequired(), Email(), Length(max=160)]
    )

    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8)]
    )

    confirm = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password")]
    )

    submit = SubmitField("Create account")


class LoginForm(FlaskForm):
    email = StringField(
        "Email",
        validators=[DataRequired(), Email()]
    )

    password = PasswordField(
        "Password",
        validators=[DataRequired()]
    )

    submit = SubmitField("Sign in")


class ContainerForm(FlaskForm):
    name = StringField(
        "Container name",
        validators=[DataRequired(), Length(min=2, max=120)]
    )

    submit = SubmitField("Create container")


# --------------------------------------------------
# NOTIFICATION CONTEXT
# --------------------------------------------------

@app.context_processor
def inject_notifications():
    count = 0

    if current_user.is_authenticated:
        count = Notification.objects(
            user=current_user._get_current_object(),
            is_read=False
        ).count()

    return {"unread_notifications": count}


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    return render_template("index.html")


# --------------------------------------------------
# REGISTER
# --------------------------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()

    if form.validate_on_submit():
        email = form.email.data.strip().lower()

        if User.objects(email=email).first():
            flash("That email is already registered.", "error")

        else:
            user = User(
                name=form.name.data.strip(),
                email=email
            )

            user.set_password(form.password.data)
            user.save()

            login_user(user)

            flash("Welcome to TripShare.", "success")

            return redirect(url_for("dashboard"))

    return render_template(
        "auth.html",
        form=form,
        mode="register"
    )


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()

    if form.validate_on_submit():
        user = User.objects(
            email=form.email.data.strip().lower()
        ).first()

        if user and user.check_password(form.password.data):
            login_user(user)
            return redirect(url_for("dashboard"))

        flash("Email or password is incorrect.", "error")

    return render_template(
        "auth.html",
        form=form,
        mode="login"
    )


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@app.post("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


# --------------------------------------------------
# DASHBOARD
# --------------------------------------------------

@app.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    form = ContainerForm()

    if form.validate_on_submit():
        c = Container(
            name=form.name.data.strip(),
            owner=current_user._get_current_object()
        ).save()

        Membership(
            container=c,
            user=current_user._get_current_object()
        ).save()

        log_activity(
            c,
            "container_created",
            c.name + " was created"
        )

        return redirect(
            url_for("container_page", token=c.invite_token)
        )

    owned = list(
        Container.objects(
            owner=current_user._get_current_object()
        ).order_by("-created_at")
    )

    memberships = Membership.objects(
        user=current_user._get_current_object()
    )

    joined = []
    ownerless = []

    for m in memberships:
        if m.container.owner and m.container.owner.id == current_user.id:
            continue

        if m.container.owner:
            joined.append(m.container)
        else:
            ownerless.append(m.container)

    return render_template(
        "dashboard.html",
        form=form,
        owned=owned,
        joined=joined,
        ownerless=ownerless
    )


# --------------------------------------------------
# JOIN CONTAINER
# --------------------------------------------------

@app.route("/join/<token>", methods=["GET", "POST"])
@login_required
def join(token):
    c = first_or_404(
        Container.objects(invite_token=token)
    )

    if not c.invite_enabled:
        abort(410)

    if can_access(c):
        return redirect(
            url_for("container_page", token=token)
        )

    old = JoinRequest.objects(
        container=c,
        user=current_user._get_current_object()
    ).first()

    if old and old.status == "pending":
        return render_template(
            "join_wait.html",
            container=c,
            pending=True
        )

    if old and old.status == "rejected":
        old.status = "pending"
        old.created_at = datetime.utcnow()
        old.save()

    elif not old:
        old = JoinRequest(
            container=c,
            user=current_user._get_current_object(),
            status="pending"
        ).save()

    if c.owner is None:
        old.status = "approved"
        old.save()

        Membership(
            container=c,
            user=current_user._get_current_object()
        ).save()

        c.owner = current_user._get_current_object()
        c.save()

        log_activity(
            c,
            "ownership_restored",
            current_user.name + " became owner of the ownerless container"
        )

        notify_members(
            c,
            current_user.name + " became the new container owner.",
            exclude_user_id=current_user.id
        )

        flash("You are now the container owner.", "success")

        return redirect(
            url_for("container_page", token=token)
        )

    flash(
        "Your request was sent to the container owner.",
        "success"
    )

    return render_template(
        "join_wait.html",
        container=c,
        pending=True
    )


# --------------------------------------------------
# APPROVE / REJECT JOIN REQUEST
# --------------------------------------------------

@app.post("/join-request/<req_id>/<decision>")
@login_required
def decide_join(req_id, decision):
    req = get_doc(JoinRequest, req_id) or abort(404)

    c = req.container
    owner_required(c)

    if req.status != "pending" or decision not in ("approve", "reject"):
        abort(400)

    if decision == "approve":
        req.status = "approved"
        req.save()

        if not Membership.objects(
            container=c,
            user=req.user
        ).first():
            Membership(
                container=c,
                user=req.user
            ).save()

        Notification(
            user=req.user,
            container=c,
            message="Your request to join " + c.name + " was approved."
        ).save()

        log_activity(
            c,
            "member_joined",
            req.user.name + " joined the container"
        )

        notify_members(
            c,
            req.user.name + " joined " + c.name + ".",
            exclude_user_id=req.user.id
        )

    else:
        req.status = "rejected"
        req.save()

        Notification(
            user=req.user,
            container=c,
            message="Your request to join " + c.name + " was declined."
        ).save()

    return redirect(
        url_for("container_page", token=c.invite_token)
    )


# --------------------------------------------------
# CONTAINER PAGE
# --------------------------------------------------

@app.route("/c/<token>")
@login_required
def container_page(token):
    c = first_or_404(
        Container.objects(invite_token=token)
    )

    if not can_access(c):
        return redirect(url_for("join", token=token))

    media = list(
        Media.objects(container=c).order_by("-uploaded_at")
    )

    pending = (
        list(JoinRequest.objects(container=c, status="pending"))
        if c.owner and c.owner.id == current_user.id
        else []
    )

    return render_template(
        "container.html",
        c=c,
        photos=[m for m in media if m.media_type == "photo"],
        videos=[m for m in media if m.media_type == "video"],
        pending=pending,
        is_owner=bool(
            c.owner and c.owner.id == current_user.id
        )
    )


# --------------------------------------------------
# CONTAINER SETTINGS
# --------------------------------------------------

@app.post("/container/<container_id>/settings")
@login_required
def container_settings(container_id):
    c = get_doc(Container, container_id) or abort(404)

    owner_required(c)

    name = request.form.get("name", "").strip()

    if len(name) >= 2:
        c.name = name[:120]

    action = request.form.get("action")

    if action == "disable_invite":
        c.invite_enabled = False

    elif action == "enable_invite":
        c.invite_enabled = True

    elif action == "close":
        c.is_closed = True

    elif action == "reopen":
        c.is_closed = False

    c.save()

    log_activity(
        c,
        "container_settings",
        "Container settings changed: " + (action or "renamed")
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
    )


# --------------------------------------------------
# REMOVE MEMBER
# --------------------------------------------------

@app.post("/container/<container_id>/remove/<user_id>")
@login_required
def remove_member(container_id, user_id):
    c = get_doc(Container, container_id) or abort(404)

    owner_required(c)

    if c.owner and str(c.owner.id) == str(user_id):
        abort(400)

    m = first_or_404(
        Membership.objects(
            container=c,
            user=ObjectId(user_id)
        )
    )

    name = m.user.name
    removed_user = m.user

    m.delete()

    log_activity(
        c,
        "member_removed",
        name + " was removed"
    )

    Notification(
        user=removed_user,
        container=c,
        message="You were removed from " + c.name + "."
    ).save()

    return redirect(
        url_for("container_page", token=c.invite_token)
    )


# --------------------------------------------------
# LEAVE CONTAINER
# --------------------------------------------------

@app.post("/container/<container_id>/leave")
@login_required
def leave_container(container_id):
    c = get_doc(Container, container_id) or abort(404)

    m = Membership.objects(
        container=c,
        user=current_user._get_current_object()
    ).first()

    if not m:
        abort(403)

    name = current_user.name
    m.delete()

    if c.owner and c.owner.id == current_user.id:
        next_member = Membership.objects(
            container=c
        ).order_by("joined_at").first()

        c.owner = next_member.user if next_member else None
        c.save()

        if next_member:
            Notification(
                user=next_member.user,
                container=c,
                message="You are now the owner of " + c.name + "."
            ).save()

    log_activity(
        c,
        "member_left",
        name + " left the container"
    )

    flash("You left the container.", "success")

    return redirect(url_for("dashboard"))


# --------------------------------------------------
# TRANSFER OWNERSHIP
# --------------------------------------------------

@app.post("/container/<container_id>/transfer/<user_id>")
@login_required
def transfer_owner(container_id, user_id):
    c = get_doc(Container, container_id) or abort(404)

    owner_required(c)

    m = Membership.objects(
        container=c,
        user=ObjectId(user_id)
    ).first()

    if not m:
        abort(400)

    old = current_user.name

    c.owner = m.user
    c.save()

    log_activity(
        c,
        "ownership_transferred",
        old + " transferred ownership"
    )

    Notification(
        user=m.user,
        container=c,
        message="You are now the owner of " + c.name + "."
    ).save()

    return redirect(
        url_for("container_page", token=c.invite_token)
    )


# --------------------------------------------------
# UPLOAD PHOTO / VIDEO
# --------------------------------------------------

@app.post("/upload/<token>")
@login_required
def upload(token):
    c = first_or_404(
        Container.objects(invite_token=token)
    )

    member_required(c)

    if c.is_closed:
        return jsonify(
            error="This container is closed. New uploads are disabled."
        ), 403

    f = request.files.get("file")

    if not f or not f.filename:
        return jsonify(error="No file selected."), 400

    original = secure_filename(f.filename) or "upload"

    ext = os.path.splitext(original)[1].lower()

    if ext not in ALLOWED_EXTENSIONS:
        return jsonify(error="Unsupported file type."), 400

    stored = uuid.uuid4().hex + ext

    path = os.path.join(UPLOAD_DIR, stored)

    f.save(path)

    kind = (
        "video"
        if ext in VIDEO_EXTENSIONS or (f.mimetype or "").startswith("video/")
        else "photo"
    )

    item = Media(
        container=c,
        uploader=current_user._get_current_object(),
        stored_name=stored,
        original_name=original,
        media_type=kind,
        file_size=os.path.getsize(path)
    ).save()

    log_activity(
        c,
        "media_uploaded",
        current_user.name + " uploaded " + original
    )

    notify_members(
        c,
        current_user.name + " uploaded a " + kind + " to " + c.name + ".",
        exclude_user_id=current_user.id
    )

    return jsonify(
        ok=True,
        id=str(item.id),
        url=url_for("media_file", media_id=str(item.id)),
        download_url=url_for("download_media", media_id=str(item.id)),
        media_type=kind,
        uploader=current_user.name,
        original_name=original,
        file_size=item.file_size,
        uploaded_at=item.uploaded_at.strftime("%d %b %Y, %I:%M %p")
    )


# --------------------------------------------------
# VIEW MEDIA
# --------------------------------------------------

@app.get("/media/<media_id>")
@login_required
def media_file(media_id):
    item = get_doc(Media, media_id) or abort(404)

    media_access(item)

    return send_from_directory(
        UPLOAD_DIR,
        item.stored_name
    )


# --------------------------------------------------
# DOWNLOAD MEDIA
# --------------------------------------------------

@app.get("/media/<media_id>/download")
@login_required
def download_media(media_id):
    item = get_doc(Media, media_id) or abort(404)

    c = media_access(item)

    Activity(
        container=c,
        actor=current_user._get_current_object(),
        action="media_downloaded",
        detail=current_user.name + " downloaded " + item.original_name
    ).save()

    return send_from_directory(
        UPLOAD_DIR,
        item.stored_name,
        as_attachment=True,
        download_name=item.original_name
    )


# --------------------------------------------------
# DELETE MEDIA
# --------------------------------------------------

@app.post("/media/<media_id>/delete")
@login_required
def delete_media(media_id):
    item = get_doc(Media, media_id) or abort(404)

    c = media_access(item)

    if item.uploader.id != current_user.id:
        abort(403)

    path = os.path.join(UPLOAD_DIR, item.stored_name)

    if os.path.exists(path):
        os.remove(path)

    log_activity(
        c,
        "media_deleted",
        current_user.name + " deleted their upload " + item.original_name
    )

    Comment.objects(media=item).delete()
    Reaction.objects(media=item).delete()

    item.delete()

    flash(
        "Your upload was deleted from the shared container.",
        "success"
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
    )


# --------------------------------------------------
# ADD COMMENT
# --------------------------------------------------

@app.post("/media/<media_id>/comment")
@login_required
def add_comment(media_id):
    item = get_doc(Media, media_id) or abort(404)

    c = media_access(item)

    body = request.form.get("body", "").strip()

    if not body or len(body) > 1500:
        abort(400)

    Comment(
        media=item,
        user=current_user._get_current_object(),
        body=body
    ).save()

    log_activity(
        c,
        "comment_added",
        current_user.name + " commented on " + item.original_name
    )

    notify_members(
        c,
        current_user.name + " commented on media in " + c.name + ".",
        exclude_user_id=current_user.id
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
        + "#media-" + str(item.id)
    )


# --------------------------------------------------
# EDIT COMMENT
# --------------------------------------------------

@app.post("/comment/<comment_id>/edit")
@login_required
def edit_comment(comment_id):
    comment = get_doc(Comment, comment_id) or abort(404)

    c = media_access(comment.media)

    if comment.user.id != current_user.id:
        abort(403)

    body = request.form.get("body", "").strip()

    if not body or len(body) > 1500:
        abort(400)

    comment.body = body
    comment.updated_at = datetime.utcnow()
    comment.save()

    log_activity(
        c,
        "comment_edited",
        current_user.name + " edited a comment"
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
        + "#media-" + str(comment.media.id)
    )


# --------------------------------------------------
# DELETE COMMENT
# --------------------------------------------------

@app.post("/comment/<comment_id>/delete")
@login_required
def delete_comment(comment_id):
    comment = get_doc(Comment, comment_id) or abort(404)

    c = media_access(comment.media)

    if comment.user.id != current_user.id:
        abort(403)

    mid = str(comment.media.id)

    comment.delete()

    log_activity(
        c,
        "comment_deleted",
        current_user.name + " deleted a comment"
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
        + "#media-" + mid
    )


# --------------------------------------------------
# EMOJI REACTIONS
# --------------------------------------------------

@app.post("/media/<media_id>/react")
@login_required
def react(media_id):
    item = get_doc(Media, media_id) or abort(404)

    c = media_access(item)

    emoji = request.form.get("emoji", "❤️")

    if emoji not in {"❤️", "😂", "😍", "👏", "🔥", "👍"}:
        abort(400)

    existing = Reaction.objects(
        media=item,
        user=current_user._get_current_object(),
        emoji=emoji
    ).first()

    if existing:
        existing.delete()

    else:
        Reaction(
            media=item,
            user=current_user._get_current_object(),
            emoji=emoji
        ).save()

    log_activity(
        c,
        "reaction_changed",
        current_user.name + " reacted to " + item.original_name
    )

    return redirect(
        url_for("container_page", token=c.invite_token)
        + "#media-" + str(item.id)
    )


# --------------------------------------------------
# ACTIVITY HISTORY
# --------------------------------------------------

@app.get("/activity/<container_id>")
@login_required
def activity(container_id):
    c = get_doc(Container, container_id) or abort(404)

    owner_required(c)

    rows = Activity.objects(
        container=c
    ).order_by("-created_at").limit(500)

    return render_template(
        "activity.html",
        c=c,
        rows=rows
    )


# --------------------------------------------------
# NOTIFICATIONS
# --------------------------------------------------

@app.get("/notifications")
@login_required
def notifications():
    rows = list(
        Notification.objects(
            user=current_user._get_current_object()
        ).order_by("-created_at").limit(100)
    )

    for row in rows:
        row.is_read = True
        row.save()

    return render_template(
        "notifications.html",
        rows=rows
    )


# --------------------------------------------------
# DOWNLOAD COMPLETE CONTAINER AS ZIP
# --------------------------------------------------

@app.get("/container/<container_id>/download-zip")
@login_required
def download_zip(container_id):
    c = get_doc(Container, container_id) or abort(404)

    member_required(c)

    items = Media.objects(container=c)

    memory = io.BytesIO()

    with zipfile.ZipFile(
        memory,
        "w",
        zipfile.ZIP_DEFLATED
    ) as z:

        for item in items:
            path = os.path.join(UPLOAD_DIR, item.stored_name)

            if os.path.exists(path):
                z.write(
                    path,
                    arcname=item.media_type + "/" + item.original_name
                )

    memory.seek(0)

    Activity(
        container=c,
        actor=current_user._get_current_object(),
        action="container_downloaded",
        detail=current_user.name + " downloaded the container ZIP"
    ).save()

    return send_file(
        memory,
        mimetype="application/zip",
        as_attachment=True,
        download_name=(secure_filename(c.name) or "tripshare") + ".zip"
    )


# --------------------------------------------------
# ERROR HANDLERS
# --------------------------------------------------

@app.errorhandler(403)
def forbidden(_):
    return render_template(
        "message.html",
        title="Access denied",
        message="You do not have permission to perform this action."
    ), 403


@app.errorhandler(410)
def gone(_):
    return render_template(
        "message.html",
        title="Invitation disabled",
        message="The owner has disabled this invitation link."
    ), 410


@app.errorhandler(413)
def too_large(_):
    return render_template(
        "message.html",
        title="File too large",
        message="The development server limit is 250 MB per file."
    ), 413


# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True)
