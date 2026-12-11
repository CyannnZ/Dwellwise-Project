"""Private project artifacts. Evidence snapshots are not current query references."""
import base64
import binascii
from io import BytesIO
import secrets
from typing import Literal
from fastapi import APIRouter,Depends,Request,Response
from pydantic import Field
from ..schemas import DTO
from ..agent.contracts import AdvisorEvidence,ImageAttachment
from ..memory.contracts import CreateMemory
from ..core.errors import ApiError
from ..sessions.dependencies import owner_for,session_for
from ..repositories.private_store import now,encode

router=APIRouter(prefix='/api/v1/projects')

class SaveListing(DTO):
    task_id: str = Field(min_length=1,max_length=96)
    listing_id: str = Field(min_length=1,max_length=200)

class SavedListing(DTO):
    listing_id: str
    packet: AdvisorEvidence
    saved_at: str

class ImageUpload(DTO):
    filename: str = Field(min_length=1,max_length=200)
    data: str = Field(min_length=1,max_length=7_000_000)

def image_row(repository,owner,project_id,image_id):
    with repository.connect() as db:
        repository._project(db,owner,project_id)
        row=db.execute('SELECT * FROM images WHERE id=? AND project_id=? AND owner_id=?',(image_id,project_id,owner)).fetchone()
    if not row:raise ApiError(404,'image_not_found','The image does not exist or does not belong to this project.')
    return row

def image_view(row):
    return {'id':row['id'],'url':f"/api/v1/projects/{row['project_id']}/images/{row['id']}",
            'mime_type':row['mime_type'],'filename':row['filename']}

def attachment_views(repository,owner,project_id,ids):
    if len(ids)!=len(set(ids)):raise ApiError(422,'duplicate_image','This image is already attached.')
    return [image_view(image_row(repository,owner,project_id,identifier)) for identifier in ids]

def validate_listing_attachments(repository,owner,project_id,ids):
    if not ids:return
    known=set()
    with repository.connect() as db:
        repository._project(db,owner,project_id)
        known.update(row['listing_id'] for row in db.execute('SELECT listing_id FROM wishlist WHERE owner_id=? AND project_id=?',(owner,project_id)))
    for task in repository.tasks(owner,project_id):
        for packet in (task.get('result') or {}).get('evidence',[]):
            payload=packet.get('payload') or {}
            for key in ('leads','rows'):
                known.update(row.get('lead_ref') or row.get('id') for row in payload.get(key,[]))
    if len(set(ids))!=len(ids) or not set(ids)<=known:
        raise ApiError(422,'listing_attachment_invalid','Choose a listing from this project.')

@router.get('/{project_id}/wishlist',response_model=list[SavedListing])
def wishlist(project_id:str,request:Request):
    import json
    repository=request.app.state.private;owner=owner_for(request)
    with repository.connect() as db:
        repository._project(db,owner,project_id)
        rows=db.execute('SELECT listing_id,packet,saved_at FROM wishlist WHERE owner_id=? AND project_id=? ORDER BY saved_at',(owner,project_id)).fetchall()
    return [{'listing_id':row['listing_id'],'packet':json.loads(row['packet']),'saved_at':row['saved_at']} for row in rows]

@router.post('/{project_id}/wishlist',response_model=list[SavedListing])
def save_listing(project_id:str,body:SaveListing,request:Request):
    repository=request.app.state.private;owner=owner_for(request);task=repository.task(owner,body.task_id)
    if task['project_id']!=project_id:raise ApiError(404,'listing_not_found','This listing does not belong to this project.')
    packet=None
    for evidence in (task.get('result') or {}).get('evidence',[]):
        payload=evidence.get('payload') or {}
        for key in ('leads','rows'):
            match=next((row for row in payload.get(key,[]) if (row.get('lead_ref') or row.get('id'))==body.listing_id),None)
            if match is not None:
                packet={'tool_name':evidence['tool_name'],'result_ref':evidence.get('result_ref'),'data_mode':evidence['data_mode'],
                        'payload':{key:[match],**{k:payload[k] for k in ('searched_at','observed_at') if k in payload}}}
                break
    if packet is None:raise ApiError(404,'listing_not_found','No saved search evidence was found for this listing.')
    with repository.connect() as db:
        repository._project(db,owner,project_id)
        db.execute('INSERT INTO wishlist VALUES(?,?,?,?,?) ON CONFLICT(project_id,listing_id) DO UPDATE SET packet=excluded.packet',
                   (owner,project_id,body.listing_id,encode(packet),now()))
    return wishlist(project_id,request)

@router.delete('/{project_id}/wishlist/{listing_id}')
def remove_listing(project_id:str,listing_id:str,request:Request):
    repository=request.app.state.private;owner=owner_for(request)
    with repository.connect() as db:
        repository._project(db,owner,project_id)
        db.execute('DELETE FROM wishlist WHERE owner_id=? AND project_id=? AND listing_id=?',(owner,project_id,listing_id))
    return {'status':'removed'}

@router.post('/{project_id}/images',response_model=ImageAttachment)
def upload_image(project_id:str,body:ImageUpload,request:Request):
    from PIL import Image,UnidentifiedImageError
    repository=request.app.state.private;owner=owner_for(request);repository.project(owner,project_id)
    try:
        content=base64.b64decode(body.data,validate=True)
        if len(content)>5*1024*1024:raise ValueError('size')
        with Image.open(BytesIO(content)) as picture:
            mime={'PNG':'image/png','JPEG':'image/jpeg','WEBP':'image/webp'}.get(picture.format)
            if not mime or picture.width*picture.height>20_000_000 or getattr(picture,'n_frames',1)!=1:raise ValueError('format')
            picture.verify()
    except (ValueError,binascii.Error,UnidentifiedImageError,OSError,Image.DecompressionBombError):
        raise ApiError(422,'invalid_image','Use a still PNG, JPEG or WebP image of 5 MB or less.') from None
    identifier=secrets.token_hex(16)
    with repository.connect() as db:
        db.execute('INSERT INTO images VALUES(?,?,?,?,?,?,?)',(identifier,owner,project_id,mime,body.filename,content,now()))
    return image_view(image_row(repository,owner,project_id,identifier))

@router.get('/{project_id}/images/{image_id}')
def read_image(project_id:str,image_id:str,request:Request):
    row=image_row(request.app.state.private,owner_for(request),project_id,image_id)
    return Response(row['content'],media_type=row['mime_type'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

class ChatMemory(DTO):
    """"Remember …" typed in chat. The host picks the category; the user picks the scope."""
    scope: Literal['project','user']
    content: str = Field(min_length=1,max_length=2000)

@router.post('/{project_id}/memory')
def remember(project_id:str,body:ChatMemory,request:Request,session=Depends(session_for,scope='function')):
    from ..memory.rules import classify
    from ..agent.progress import is_chinese
    if session.project_id!=project_id:raise ApiError(409,'project_changed','Please reopen the project.')
    memory=CreateMemory(scope=body.scope,project_id=project_id if body.scope=='project' else None,
                        category=classify(body.content,body.scope),content=body.content,confirmed=True)
    row=request.app.state.private.put_memory(session.owner_id,memory)
    zh=is_chinese(body.content)
    said=(('仅在这个项目记住：' if body.scope=='project' else '在所有项目记住：') if zh else
          ('Remember for this project: ' if body.scope=='project' else 'Remember for all my projects: '))+body.content
    reply=(('已记住，只用于这个项目。' if body.scope=='project' else '已记住，可用于你之后的项目。') if zh else
           ('Got it, I will remember that for this project.' if body.scope=='project' else 'Got it, I will remember that for your future projects too.'))
    session.messages.extend([
        {'request_id':row['id']+':user','task_id':None,'role':'user','text':said,'created_at':now()},
        {'request_id':row['id']+':reply','task_id':None,'role':'assistant','text':reply,'created_at':now()}])
    return {'status':'saved','id':row['id'],'category':row['category']}
