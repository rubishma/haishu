"""Run the existing local suite plus phase 5 extensions on fresh databases."""
if __name__=='__main__':
    import os
    os.environ['HS_REHEARSAL']='5'
    os.environ.setdefault('HS_QA_OFFSET','50')
    import accept_phase4
    accept_phase4.main()
