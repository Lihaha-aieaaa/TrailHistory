"""One pixel grid for Finder, Start, freedesktop, the manager and the status menu."""
import functools,struct,zlib

PALETTE=dict(t=0x19a69e,m=0x40edc5,b=0x92ffe0,w=0xf4ffff,i=0x102744,y=0xffca5c,o=0xff8843)
PIN=('.....yy.....','.....oo.....','.....mm.....','..bbbbbbbb..','.bmmmmmmmmt.',
     'bmiiiiiiiimt','bmiiiiiiiimt','bmiwwiiwwimt','bmiwwiiwwimt','bmiiiiiiiimt',
     '.bmmmmmmmmt.','..mmmmmmmt..','...tmmmmt...','....tmmt....','.....tt.....')
MENU=('..........##....','........######..','.......########.','.......##.##.##.',
      '.......##.##.##.','..####.########.','.#####..######..','.##.......##....',
      '.#############..','..#############.','.............##.','..####.......##.',
      '.##############.','.##..#########..','.############...','..####..........')

def grid():
    canvas=[[None]*32 for _ in range(32)]
    def rect(rgb,x,y,w=1,h=1):
        for row in canvas[y:y+h]:row[x:x+w]=[rgb]*w
    # City blocks and stepped GPS trail.
    rect(0x405893,3,4,5,4)
    rect(0x405893,3,8,3,2)
    rect(0x405893,9,3,4,3)
    rect(0x364c83,3,11,2,5)
    rect(0x233564,27,17,2,5)
    rect(0x202d55,25,23,4,4)
    rect(0x24335d,15,27,5,2)
    rect(0x26365f,3,22,2,4)
    for segment in [(9,24,13,2),(21,23,2,2),(22,21,2,3),(21,20,2,2),(9,19,13,2),
                    (8,18,2,2),(7,13,2,6),(8,12,2,2),(9,11,6,2)]:rect(0xe9eeff,*segment)
    rect(0x6079b4,10,13,4)
    rect(0x485f95,10,21,10)
    rect(0x485f95,11,26,10)
    rect(0xfff0bc,5,23,6,4)
    rect(0xfff0bc,6,22,4,6)
    rect(0xff9640,6,23,4,4)
    rect(0xffcb61,6,23,4,3)
    rect(0xfff5ba,7,23)
    for y,row in enumerate(PIN,4):
        for x,pixel in enumerate(row,15):
            if pixel!='.':rect(PALETTE[pixel],x,y)
    return canvas

def chunk(key,value):
    return struct.pack('>I',len(value))+key+value+struct.pack('>I',zlib.crc32(key+value))

@functools.lru_cache(maxsize=12)
def png(size,template=False):
    canvas=grid()
    raw=bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            if template:
                alpha=255 if MENU[y*16//size][x*16//size]=='#' else 0
                raw.extend((0,0,0,alpha))
                continue
            i,j=(x+.5)*32/size,(y+.5)*32/size
            dx,dy=max(abs(i-16)-7.18,0),max(abs(j-16)-7.18,0)
            distance=5.88-(dx*dx+dy*dy)**.5
            coverage=min(1,max(0,distance*size/32+.5))
            if not coverage:
                raw.extend((0,0,0,0))
                continue
            rgb=canvas[int(j)][int(i)]
            if rgb:
                r,g,b=rgb>>16,rgb>>8&255,rgb&255
            else:
                light=min(1,max(0,(29-.28*i-.72*j)/26))
                r,g,b=18+39*light,25+50*light,48+90*light
            rim=.16 if distance<.16 else 0
            raw.extend((int(r+(255-r)*rim),int(g+(255-g)*rim),int(b+(255-b)*rim),round(coverage*255)))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))+
            chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b''))

def ico():
    sizes=(16,32,48,64,128,256)
    table=bytearray(struct.pack('<HHH',0,1,len(sizes)))
    offset=len(table)+16*len(sizes)
    for size in sizes:
        data=png(size)
        table.extend(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(data),offset))
        offset+=len(data)
    return bytes(table)+b''.join(map(png,sizes))

def iconset(folder):
    for size in (16,32,128,256,512):
        for scale in (1,2):
            name=f'icon_{size}x{size}'+('@2x' if scale==2 else '')+'.png'
            (folder/name).write_bytes(png(size*scale))

def mark():
    """Inline the same pixels in offline reports without images, data URLs or network requests."""
    rows=['<svg class="icon" viewBox="0 0 32 32" aria-hidden="true" shape-rendering="crispEdges">']
    for y,row in enumerate(grid()):
        start=0
        for x in range(1,len(row)+1):
            if x<len(row) and row[x]==row[start]:continue
            if row[start]:rows.append(f'<path fill="#{row[start]:06x}" d="M{start} {y}h{x-start}v1H{start}z"/>')
            start=x
    return ''.join(rows)+'</svg>'
