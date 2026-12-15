"""Isolated fixed decoder. Its verdict is not image-format conformance."""
import io
import json
import sys
import warnings


def decode(raw,fmt):
    from PIL import Image,ImageFile,features,UnidentifiedImageError
    if (Image.__version__!='12.3.0' or features.version('libjpeg_turbo')!='3.1.4.1'
            or features.version('webp')!='1.6.0' or features.version('zlib')!='1.3.1'):
        raise RuntimeError('fixed raster codec version mismatch')
    ImageFile.LOAD_TRUNCATED_IMAGES=False
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(raw),formats=[fmt]) as im:im.verify()
            with Image.open(io.BytesIO(raw),formats=[fmt]) as im:
                frames=getattr(im,'n_frames',1)
                for i in range(frames):im.seek(i);im.load()
            return {'kind':'decoded','frames':frames}
        except (Image.DecompressionBombWarning,Image.DecompressionBombError,MemoryError,NotImplementedError):
            return {'kind':'unproved'}
        except (UnidentifiedImageError,OSError,SyntaxError,ValueError,EOFError):
            return {'kind':'rejected'}


if __name__=='__main__':
    if len(sys.argv)!=2 or sys.argv[1] not in ('JPEG','PNG','WEBP'):raise ValueError('unsupported fixed decoder format')
    sys.stdout.write(json.dumps(decode(sys.stdin.buffer.read(),sys.argv[1])))
