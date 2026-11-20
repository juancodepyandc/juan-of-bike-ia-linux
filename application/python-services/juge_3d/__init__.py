"""juge_3d — mesures générales d'un livrable 3D, sans aucune règle propre à un sujet.

Chaque module mesure une famille de grandeurs physiques ou géométriques sur le fichier livré, tel qu'un viewer
le lira. Une mesure ne connaît ni le nom du sujet ni la demande : elle décrit ce qui est dans le fichier. C'est
le verdict, en aval, qui confronte ces mesures à ce que la demande attendait.

Aucune mesure ne dépend du GPU : le juge ne doit jamais tomber avec le matériel qu'il surveille.
"""
