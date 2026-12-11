"""Extract only the answer string from partial structured output, in memory."""
import time


class AnswerPreview:
    def __init__(self,emit):
        self.emit=emit
        self.buffer=''
        self.previous=''
        self.last_emit=0.0

    def feed(self,delta):
        self.buffer+=delta
        if len(self.buffer)>64000:return
        try:
            import jiter
            value=jiter.from_json(self.buffer.encode('utf-8'),partial_mode='trailing-strings')
        except (ImportError,ValueError):return
        text=value.get('answer') if isinstance(value,dict) else None
        if not isinstance(text,str) or not text or text==self.previous:return
        # Withhold incomplete Unicode escapes/surrogates; never emit reasoning,
        # JSON syntax, proposal values or other structured output fields.
        if any(0xD800<=ord(char)<=0xDFFF for char in text):return
        now=time.monotonic()
        if self.previous and now-self.last_emit<0.08:return
        self.previous=text;self.last_emit=now
        self.emit({'type':'answer_preview','text':text[:6000],'validated':False})
