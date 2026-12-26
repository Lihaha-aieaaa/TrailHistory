"""Infer paths from exact tracked source trees, independently of Git branches."""

def layout(versions):
    """Return one drawing row per version, newest first.

    Numbers refer to the original chronological list. An origin is a prior
    observation of the same tree. A parent is the inferred path to draw.
    Filtered history breaks both inferences. No snapshot is ever modified.
    Treat line triples as read-only, since one edge can span several rows.
    """
    rows=[]
    seen={}
    tip=None
    for number,version in enumerate(versions,1):
        tree=version.get('tree')
        boundary=bool(version.get('uncertain_steps') or version.get('unconfirmed') or not tree)
        row=dict(number=number,lane=0,lines=[],boundary=boundary,state='unknown',
                 origin=None,abandoned_by=None,parent=None)
        rows.append(row)
        if boundary:
            seen.clear()
            tip=None
            continue
        origin=seen.get(tree)
        if origin is not None:
            if rows[origin-1]['abandoned_by'] is None:
                # The tree is on the current path. Follow parent links so an
                # earlier nested reversal retains its own point of return.
                while tip!=origin:
                    old=rows[tip-1]
                    old.update(state='reverted',abandoned_by=number)
                    tip=old['parent']
            else:
                # Reuse of an earlier side path proves the source recurred.
                # Keep the intervening path intact and avoid inventing a merge.
                previous=origin
                while previous and rows[previous-1]['abandoned_by'] is not None:
                    old=rows[previous-1]
                    old.update(state='repeat',abandoned_by=None)
                    previous=old['origin']
        row.update(state='restored' if origin else 'continued',origin=origin,parent=tip)
        seen[tree]=tip=number
    if tip:rows[-1]['state']='current'
    rows.reverse()
    _draw(rows)
    return rows

def _draw(rows):
    """Each open return spans a nested side path, ending at its older fork."""
    spans=[]
    for row in rows:
        number=row['number']
        if spans and spans[-1][0]==number:spans.pop()
        lane=row['lane']=len(spans)
        parent=row['parent']
        if parent is None:continue
        # Long edges pass straight through. The last segment of a side path
        # slopes inward to its fork and keeps the side path's color.
        target=lane-1 if spans and spans[-1][0]==number-1 else lane
        segment=[lane,target,lane]
        row['lines']=[line for _,line in spans]+[segment]
        if parent<number-1:spans.append((parent,segment))
