"""One cancellable chat worker per turn. Concurrent search calls use isolated workers."""
import multiprocessing

from .client import ModelError, OpenAIClient


def _serve(pipe, settings):
    client = OpenAIClient(settings)
    try:
        while True:
            message = pipe.recv()
            if message is None:
                break
            method, arguments, stream = message
            try:
                if stream:
                    arguments['on_delta'] = lambda text: pipe.send(('delta', text))
                pipe.send(('reply', getattr(client, method)(**arguments)))
            except Exception as error:
                detail = (error.code, list(error.detail)) if isinstance(error, ModelError) else ('model_transport_error', [])
                pipe.send(('error', detail))
    except (EOFError, OSError):
        pass
    finally:
        client.close()
        pipe.close()


class CancellableClient:
    def __init__(self, settings, cancelled):
        self.settings = settings
        self.cancelled = cancelled
        self.worker = self.channel = None

    def _start(self):
        context = multiprocessing.get_context('spawn')
        parent, child = context.Pipe()
        worker = context.Process(target=_serve, args=(child, self.settings), daemon=True)
        try:
            worker.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self.worker, self.channel = worker, parent

    def close(self):
        worker, channel = self.worker, self.channel
        self.worker = self.channel = None
        if worker is None:
            return
        try:
            if worker.is_alive() and not self.cancelled.is_set():
                try:
                    channel.send(None)
                    worker.join(timeout=0.1)
                except OSError:
                    pass
        finally:
            channel.close()
            if worker.is_alive():
                worker.terminate()
            worker.join()
            worker.close()

    def _call(self, method, arguments):
        if self.cancelled.is_set():
            raise ModelError('user_cancelled')
        callback = arguments.pop('on_delta', None)
        if self.worker is None:
            self._start()
        try:
            self.channel.send((method, arguments, callback is not None))
            while not self.cancelled.is_set():
                if self.channel.poll(0.05):
                    kind, value = self.channel.recv()
                    if kind == 'error':
                        raise ModelError(*value)
                    if kind == 'reply':
                        return value
                    callback(value)
            raise ModelError('user_cancelled')
        except (EOFError, OSError):
            raise ModelError('model_transport_error') from None
        finally:
            if self.cancelled.is_set():
                self.close()

    def complete(self, **arguments):
        # The advisor loop is sequential, including calls following a tool result.
        return self._call('complete', arguments)

    def web_search(self, **arguments):
        # Areas can be searched concurrently. Never multiplex concurrent responses on the chat pipe.
        search = CancellableClient(self.settings, self.cancelled)
        try:
            return search._call('web_search', arguments)
        finally:
            search.close()
