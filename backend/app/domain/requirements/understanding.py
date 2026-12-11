"""Source-bound private task notes, never confirmed requirements or user memory."""
import re
from typing import Literal
from pydantic import Field,model_validator
from .state import Contract,FieldKey,Token


class UnderstandingItem(Contract):
    source_ref: Token
    interpretation: str = Field(min_length=1,max_length=600)
    field: FieldKey | None
    status: Literal['context','requirement','unresolved','unsupported','undecided']
    question: str | None = Field(max_length=600)

    @model_validator(mode='before')
    @classmethod
    def question_for_unresolved_item(cls,value):
        if isinstance(value,dict) and value.get('status')=='unresolved' and not value.get('question'):
            value=dict(value)
            english=not any('\u4e00'<=char<='\u9fff' for char in str(value.get('interpretation','')))
            field=value.get('field')
            if field=='destination':
                question='Which campus, teaching site, or workplace will you go to?' if english else '你主要去哪个校区、教学点或工作地点？'
            elif field=='shared_occupancy_limit':
                question='Does this headcount limit include you?' if english else '这个合租人数上限是否包括你自己？'
            else:
                question='What limit should I preserve for this item?' if english else '这项要求中有什么需要特别保留的限制？'
            value['question']=question
        return value


def source_segments(text,*,namespace=''):
    # Host IDs bind model interpretations to the actual current message. Segments
    # are evidence units, not proof that a model understood every semantic detail.
    parts=[part.strip() for part in re.split(r'[。！？!?；;\n]+|[ \t]+(?=[\u4e00-\u9fff])',text) if part.strip()]
    if len(parts)>32:
        parts=parts[:31]+['；'.join(parts[31:])]
    return [{'source_ref':f'{namespace}:s{index+1}' if namespace else f's{index+1}','text':part} for index,part in enumerate(parts)]


def validate_understanding(items,segments,*,require_all=False):
    allowed={segment['source_ref'] for segment in segments}
    used={item.source_ref for item in items}
    if not used<=allowed:
        raise ValueError('Unknown input source')
    if require_all and used!=allowed:
        raise ValueError('Unaccounted input segments')
    if any(item.status=='unresolved' and not item.question for item in items):
        raise ValueError('An unresolved item needs a clarification question')


def bound_notes(items,segments,task_id):
    by_id={segment['source_ref']:segment['text'] for segment in segments}
    return [{**item.model_dump(mode='json'),'original_text':by_id[item.source_ref],'task_id':task_id}
            for item in items]
