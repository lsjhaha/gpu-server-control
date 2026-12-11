from flask import Blueprint, jsonify, request
from models import Tag, db

bp = Blueprint("tags", __name__, url_prefix="/api/tags")


@bp.route("", methods=["GET"])
def list_tags():
    tags = Tag.query.order_by(Tag.name.asc()).all()
    return jsonify([t.to_dict() for t in tags])


@bp.route("", methods=["POST"])
def create_tag():
    data = request.json
    if not data or not data.get("name"):
        return jsonify({"error": "name is required"}), 400

    name = data["name"].strip()
    existing = Tag.query.filter_by(name=name).first()
    if existing:
        return jsonify({"error": f"tag '{name}' already exists"}), 409

    tag = Tag(
        name=name,
        description=data.get("description", ""),
        color=data.get("color", "#58a6ff"),
    )
    db.session.add(tag)
    db.session.commit()
    return jsonify(tag.to_dict()), 201


@bp.route("/<int:tag_id>", methods=["PUT"])
def update_tag(tag_id):
    tag = Tag.query.get_or_404(tag_id)
    data = request.json
    if not data:
        return jsonify({"error": "no data"}), 400

    if "name" in data:
        tag.name = data["name"].strip()
    if "description" in data:
        tag.description = data["description"]
    if "color" in data:
        tag.color = data["color"]

    db.session.commit()
    return jsonify(tag.to_dict())


@bp.route("/<int:tag_id>", methods=["DELETE"])
def delete_tag(tag_id):
    tag = Tag.query.get_or_404(tag_id)
    db.session.delete(tag)
    db.session.commit()
    return jsonify({"ok": True})
