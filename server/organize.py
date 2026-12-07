"""Collections (nested folders; a paper can be in several) and tags."""
from fastapi import APIRouter, Body, HTTPException

import db

router = APIRouter()


# ------------------------------------------------------------------ helpers
def ensure_collection(name: str, parent_id=None) -> int:
    r = db.q("SELECT id FROM collections WHERE name=? AND parent_id IS ?", (name, parent_id), one=True)
    if r:
        return r["id"]
    return db.x("INSERT INTO collections(name, parent_id, created_at) VALUES (?,?,?)", (name, parent_id, db.now()))


def ensure_collection_path(parts) -> int:
    parent = None
    for p in parts:
        parent = ensure_collection(p, parent)
    return parent


def add_to_collection(doc_id: int, coll_id: int):
    db.x("INSERT OR IGNORE INTO doc_collections(doc_id, collection_id) VALUES (?,?)", (doc_id, coll_id))


def descendants(coll_id: int) -> set:
    out, todo = {coll_id}, [coll_id]
    while todo:
        kids = [r["id"] for r in db.q("SELECT id FROM collections WHERE parent_id=?", (todo.pop(),))]
        out.update(kids)
        todo.extend(kids)
    return out


def doc_ids_in_collection(coll_id: int, recursive=True) -> set:
    ids = descendants(coll_id) if recursive else {coll_id}
    rows = db.q(f"SELECT DISTINCT doc_id FROM doc_collections WHERE collection_id IN ({','.join('?' * len(ids))})",
                tuple(ids))
    return {r["doc_id"] for r in rows}


def doc_maps():
    """doc_id -> [collection ids], doc_id -> [tag names] (for the library table)."""
    colls, tags = {}, {}
    for r in db.q("SELECT doc_id, collection_id FROM doc_collections"):
        colls.setdefault(r["doc_id"], []).append(r["collection_id"])
    for r in db.q("SELECT dt.doc_id, t.name FROM doc_tags dt JOIN tags t ON t.id=dt.tag_id ORDER BY t.name"):
        tags.setdefault(r["doc_id"], []).append(r["name"])
    return colls, tags


# ------------------------------------------------------------------ collections
@router.get("/api/collections")
def list_collections():
    rows = db.q("SELECT c.id, c.name, c.parent_id, COUNT(dc.doc_id) n FROM collections c "
                "LEFT JOIN doc_collections dc ON dc.collection_id=c.id GROUP BY c.id ORDER BY c.name COLLATE NOCASE")
    unfiled = db.q("SELECT COUNT(*) n FROM documents WHERE id NOT IN (SELECT doc_id FROM doc_collections)", one=True)["n"]
    return {"collections": [dict(r) for r in rows], "unfiled": unfiled,
            "total": db.q("SELECT COUNT(*) n FROM documents", one=True)["n"]}


@router.post("/api/collections")
def create_collection(body: dict = Body(...)):
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Name required")
    return {"id": ensure_collection(name, body.get("parent_id"))}


@router.patch("/api/collections/{cid}")
def edit_collection(cid: int, body: dict = Body(...)):
    if "name" in body and body["name"].strip():
        db.x("UPDATE collections SET name=? WHERE id=?", (body["name"].strip(), cid))
    if "parent_id" in body:
        new_parent = body["parent_id"]
        if new_parent is not None and new_parent in descendants(cid):
            raise HTTPException(400, "Cannot move a collection inside itself")
        db.x("UPDATE collections SET parent_id=? WHERE id=?", (new_parent, cid))
    return {"ok": True}


@router.delete("/api/collections/{cid}")
def delete_collection(cid: int):
    """Deletes the collection and its sub-collections. Papers stay in the library."""
    ids = descendants(cid)
    ph = ",".join("?" * len(ids))
    db.x(f"DELETE FROM doc_collections WHERE collection_id IN ({ph})", tuple(ids))
    db.x(f"DELETE FROM collections WHERE id IN ({ph})", tuple(ids))
    return {"ok": True, "deleted": len(ids)}


@router.post("/api/collections/{cid}/docs")
def collection_docs(cid: int, body: dict = Body(...)):
    ids = [int(i) for i in body.get("doc_ids", [])]
    if body.get("remove"):
        db.many("DELETE FROM doc_collections WHERE doc_id=? AND collection_id=?", [(i, cid) for i in ids])
    else:
        db.many("INSERT OR IGNORE INTO doc_collections(doc_id, collection_id) VALUES (?,?)", [(i, cid) for i in ids])
    return {"ok": True}


# ------------------------------------------------------------------ tags
@router.get("/api/tags")
def list_tags():
    return [dict(r) for r in db.q("SELECT t.id, t.name, t.color, COUNT(dt.doc_id) n FROM tags t "
                                  "LEFT JOIN doc_tags dt ON dt.tag_id=t.id GROUP BY t.id ORDER BY t.name COLLATE NOCASE")]


@router.post("/api/doc-tags")
def doc_tags(body: dict = Body(...)):
    """{doc_ids:[..], tag:'name', remove:false}"""
    name = (body.get("tag") or "").strip().lstrip("#")
    if not name:
        raise HTTPException(400, "Tag required")
    ids = [int(i) for i in body.get("doc_ids", [])]
    if body.get("remove"):
        t = db.q("SELECT id FROM tags WHERE name=?", (name,), one=True)
        if t:
            db.many("DELETE FROM doc_tags WHERE doc_id=? AND tag_id=?", [(i, t["id"]) for i in ids])
        return {"ok": True}
    db.x("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
    tid = db.q("SELECT id FROM tags WHERE name=?", (name,), one=True)["id"]
    db.many("INSERT OR IGNORE INTO doc_tags(doc_id, tag_id) VALUES (?,?)", [(i, tid) for i in ids])
    return {"ok": True}


@router.put("/api/documents/{doc_id}/tags")
def set_doc_tags(doc_id: int, body: dict = Body(...)):
    """Replace a paper's tags with the given list of names."""
    db.x("DELETE FROM doc_tags WHERE doc_id=?", (doc_id,))
    for name in {n.strip().lstrip("#") for n in body.get("tags", []) if n.strip()}:
        db.x("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
        tid = db.q("SELECT id FROM tags WHERE name=?", (name,), one=True)["id"]
        db.x("INSERT OR IGNORE INTO doc_tags(doc_id, tag_id) VALUES (?,?)", (doc_id, tid))
    db.x("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM doc_tags)")
    return {"ok": True}


@router.patch("/api/tags/{tid}")
def edit_tag(tid: int, body: dict = Body(...)):
    if body.get("name"):
        db.x("UPDATE tags SET name=? WHERE id=?", (body["name"].strip().lstrip("#"), tid))
    if "color" in body:
        db.x("UPDATE tags SET color=? WHERE id=?", (body["color"], tid))
    return {"ok": True}


@router.delete("/api/tags/{tid}")
def delete_tag(tid: int):
    db.x("DELETE FROM doc_tags WHERE tag_id=?", (tid,))
    db.x("DELETE FROM tags WHERE id=?", (tid,))
    return {"ok": True}
