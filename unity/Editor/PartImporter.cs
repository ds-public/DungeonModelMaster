using System ;
using System.Collections.Generic ;
using System.IO ;

using UnityEditor ;
using UnityEditor.SceneManagement ;

using UnityEngine ;
using UnityEngine.Rendering ;
using UnityEngine.SceneManagement ;


namespace DungeonModelMaster
{
	/// <summary>
	/// parts.json をもとに、読み込み設定、マテリアル、Prefab、AnimationClip を作る。
	/// 作成済みのものは GUID を保って更新する。書き込みは、設定したフォルダの中だけで行う。
	/// </summary>
	public static class PartImporter
	{
		// 読み込み設定を付けたことの印。以後は、利用者が変えた項目を残す
		private const string Mark = "DungeonModelMaster" ;

		[MenuItem( "Tools/DungeonModelMaster/Import", priority = 0 )]
		public static void ImportFromMenu()
		{
			if( EditorApplication.isPlayingOrWillChangePlaymode )
			{
				EditorUtility.DisplayDialog( "DungeonModelMaster", "再生を止めてから実行してください。", "OK" ) ;
				return ;
			}

			try
			{
				PartList list = Import( ImportSettings.Root ) ;
				EditorUtility.DisplayDialog( "DungeonModelMaster", $"{list.set} のパーツ {list.parts.Length} 個を取り込みました。", "OK" ) ;
			}
			catch( Exception e )
			{
				Debug.LogException( e ) ;
				EditorUtility.DisplayDialog( "DungeonModelMaster", $"取り込みを中止しました。\n{e.Message}", "OK" ) ;
			}
		}

		public static PartList Import( string root )
		{
			CheckEnvironment( root ) ;

			try
			{
				PartList list = PartList.Load( root ) ;
				AssetDatabase.Refresh() ;

				Dictionary<string, Material> materials = ImportMaterials( root, list ) ;

				// 組み立てパーツは部品の Prefab を使うため、後に作る
				var parts = new List<PartList.Part>( list.parts ) ;
				parts.Sort( ( a, b ) => a.IsAssembly.CompareTo( b.IsAssembly ) ) ;

				for( int i = 0 ; i < parts.Count ; i ++ )
				{
					EditorUtility.DisplayProgressBar( "DungeonModelMaster", parts[ i ].id, 0.5f + 0.5f * i / parts.Count ) ;

					if( parts[ i ].IsAssembly == false )
					{
						ImportModel( root, list, parts[ i ], materials ) ;
					}
					else
					{
						UpdateAssembly( root, list, parts[ i ] ) ;
					}

					foreach( PartList.Action action in parts[ i ].animations ?? Array.Empty<PartList.Action>() )
					{
						UpdateClip( root, parts[ i ], action ) ;
					}
				}

				return list ;
			}
			finally
			{
				EditorUtility.ClearProgressBar() ;
			}
		}

		/// <summary>作成済みのマテリアルを、設定で選んだシェーダーに切り替える。</summary>
		public static void SwitchShaders()
		{
			try
			{
				string root		= ImportSettings.Root ;
				CheckEnvironment( root ) ;

				PartList list	= PartList.Load( root ) ;
				Shader shader	= GetShader() ;

				foreach( PartList.Image image in GetImages( list ) )
				{
					var material = AssetDatabase.LoadAssetAtPath<Material>( GetMaterialPath( root, image ) ) ;

					if( material != null && material.shader != shader )
					{
						material.shader = shader ;
						Save( material ) ;
					}
				}
			}
			catch( Exception e )
			{
				Debug.LogException( e ) ;
				EditorUtility.DisplayDialog( "DungeonModelMaster", $"切り替えを中止しました。\n{e.Message}", "OK" ) ;
			}
		}

		//-----------------------------------------------------------

		public static string GetPrefabPath( string root, PartList list, string part )
		{
			return $"{root}/{list.GetFolder( list.Find( part ) )}/Prefabs/{part}.prefab" ;
		}

		/// <summary>アニメーション JSON と同じフォルダに、同じ名前で置く。action.name は open のように、パーツの間で重なる。</summary>
		public static string GetClipPath( string root, PartList.Action action )
		{
			return $"{root}/{PartList.GetFolder( action.file )}/Animations/{action.FileName}.anim" ;
		}

		public static string GetMaterialPath( string root, PartList.Image image )
		{
			return $"{root}/{PartList.GetFolder( image.color )}/Materials/{image.id}.mat" ;
		}

		/// <summary>元の絵と、絵柄違い。</summary>
		public static IEnumerable<PartList.Image> GetImages( PartList list )
		{
			foreach( PartList.Surface surface in list.materials )
			{
				yield return surface ;

				foreach( PartList.Image variant in surface.variants ?? Array.Empty<PartList.Image>() )
				{
					yield return variant ;
				}
			}
		}

		public static void EnsureFolder( string filePath )
		{
			string folder = filePath.Substring( 0, filePath.LastIndexOf( '/' ) ) ;

			if( AssetDatabase.IsValidFolder( folder ) == false )
			{
				EnsureFolder( folder ) ;

				int split = folder.LastIndexOf( '/' ) ;
				AssetDatabase.CreateFolder( folder.Substring( 0, split ), folder.Substring( split + 1 ) ) ;
			}
		}

		private static void CheckEnvironment( string root )
		{
			if( ImportSettings.IsValidRoot( root ) == false )
			{
				throw new DirectoryNotFoundException( $"取り込むフォルダがありません: {root}" ) ;
			}

			if( GraphicsSettings.currentRenderPipeline == null || GraphicsSettings.currentRenderPipeline.GetType().Name.Contains( "Universal" ) == false )
			{
				throw new NotSupportedException( "Universal Render Pipeline のプロジェクトで使ってください。" ) ;
			}
		}

		private static Shader GetShader()
		{
			string name		= ImportSettings.UsesSurfaceShader ? ImportSettings.SurfaceShader : ImportSettings.StandardShader ;
			Shader shader	= Shader.Find( name ) ;

			if( shader == null )
			{
				throw new FileNotFoundException( $"シェーダーがありません: {name}" ) ;
			}

			return shader ;
		}

		/// <summary>ほかのアセットを巻き込まないよう、1 つだけを保存する。</summary>
		private static void Save( UnityEngine.Object asset )
		{
			EditorUtility.SetDirty( asset ) ;
			AssetDatabase.SaveAssetIfDirty( asset ) ;
		}

		//-----------------------------------------------------------
		// テクスチャとマテリアル

		private static Dictionary<string, Material> ImportMaterials( string root, PartList list )
		{
			var materials	= new Dictionary<string, Material>() ;
			var images		= new List<PartList.Image>( GetImages( list ) ) ;

			for( int i = 0 ; i < images.Count ; i ++ )
			{
				PartList.Image image = images[ i ] ;
				EditorUtility.DisplayProgressBar( "DungeonModelMaster", image.id, 0.5f * i / images.Count ) ;

				Texture2D color		= ImportTexture( $"{root}/{image.color}", false ) ;
				Texture2D normal	= ImportTexture( $"{root}/{image.normal}", true ) ;

				string path		= GetMaterialPath( root, image ) ;
				var material	= AssetDatabase.LoadAssetAtPath<Material>( path ) ;

				if( material == null )
				{
					material = new Material( GetShader() ) ;

					// 専用シェーダーは使わないが、標準シェーダーに切り替えたときに効く
					material.SetFloat( "_Smoothness", 0.05f ) ;
					material.EnableKeyword( "_NORMALMAP" ) ;

					EnsureFolder( path ) ;
					AssetDatabase.CreateAsset( material, path ) ;
				}

				// 利用者が調整した値を残すため、テクスチャの参照だけを更新する
				if( material.GetTexture( "_BaseMap" ) != color || material.GetTexture( "_BumpMap" ) != normal )
				{
					material.SetTexture( "_BaseMap", color ) ;
					material.SetTexture( "_BumpMap", normal ) ;
					Save( material ) ;
				}

				materials.Add( image.id, material ) ;
			}

			return materials ;
		}

		private static Texture2D ImportTexture( string path, bool isNormal )
		{
			var importer = AssetImporter.GetAtPath( path ) as TextureImporter ;

			if( importer == null )
			{
				throw new FileNotFoundException( $"テクスチャがありません: {path}" ) ;
			}

			if( importer.userData != Mark )
			{
				importer.textureType	= isNormal ? TextureImporterType.NormalMap : TextureImporterType.Default ;
				importer.sRGBTexture	= isNormal == false ;
				importer.wrapMode		= TextureWrapMode.Repeat ;
				importer.mipmapEnabled	= true ;
				importer.anisoLevel		= 8 ;
				importer.userData		= Mark ;
				importer.SaveAndReimport() ;
			}

			return AssetDatabase.LoadAssetAtPath<Texture2D>( path ) ;
		}

		//-----------------------------------------------------------
		// モデルと Prefab

		private static void ImportModel( string root, PartList list, PartList.Part part, Dictionary<string, Material> materials )
		{
			string path		= $"{root}/{part.mesh}" ;
			var importer	= AssetImporter.GetAtPath( path ) as ModelImporter ;

			if( importer == null )
			{
				throw new FileNotFoundException( $"モデルがありません: {path}" ) ;
			}

			bool isChanged = importer.userData != Mark ;

			if( isChanged == true )
			{
				importer.importNormals		= ModelImporterNormals.Import ;
				importer.importTangents		= ModelImporterTangents.CalculateMikk ;
				importer.importCameras		= false ;
				importer.importLights		= false ;
				importer.importAnimation	= false ;
				importer.animationType		= ModelImporterAnimationType.None ;
				importer.userData			= Mark ;
			}

			Dictionary<AssetImporter.SourceAssetIdentifier, UnityEngine.Object> map = importer.GetExternalObjectMap() ;

			foreach( string name in part.materials )
			{
				var key = new AssetImporter.SourceAssetIdentifier( typeof( Material ), name ) ;

				// 利用者が別のマテリアルを割り当てていれば、そのまま使う
				if( map.TryGetValue( key, out UnityEngine.Object current ) == false || current == null )
				{
					importer.AddRemap( key, materials[ name ] ) ;
					isChanged = true ;
				}
			}

			if( isChanged == true )
			{
				importer.SaveAndReimport() ;
			}

			string prefabPath = GetPrefabPath( root, list, part.id ) ;

			// Prefab は FBX の実体を参照するため、作った後は FBX の変更が自動で反映される
			if( AssetDatabase.LoadAssetAtPath<GameObject>( prefabPath ) == null )
			{
				CreatePrefab( prefabPath, scene => ( GameObject )PrefabUtility.InstantiatePrefab( AssetDatabase.LoadAssetAtPath<GameObject>( path ), scene ) ) ;
			}
		}

		/// <summary>開いているシーンに影響しないよう、一時的なシーンで作る。</summary>
		private static void CreatePrefab( string path, Func<Scene, GameObject> create )
		{
			EnsureFolder( path ) ;
			Scene scene = EditorSceneManager.NewPreviewScene() ;

			try
			{
				PrefabUtility.SaveAsPrefabAsset( create( scene ), path ) ;
			}
			finally
			{
				EditorSceneManager.ClosePreviewScene( scene ) ;
			}
		}

		/// <summary>部品の Prefab を子に並べる。利用者が足したオブジェクトと部品の設定は残す。</summary>
		private static void UpdateAssembly( string root, PartList list, PartList.Part part )
		{
			string path = GetPrefabPath( root, list, part.id ) ;

			if( AssetDatabase.LoadAssetAtPath<GameObject>( path ) == null )
			{
				CreatePrefab( path, scene =>
				{
					var created = new GameObject( part.id ) ;
					SceneManager.MoveGameObjectToScene( created, scene ) ;
					return created ;
				} ) ;
			}

			GameObject contents = PrefabUtility.LoadPrefabContents( path ) ;

			try
			{
				RemoveOldNodes( root, part, contents.transform ) ;

				foreach( PartList.Node node in part.assembly )
				{
					var prefab		= AssetDatabase.LoadAssetAtPath<GameObject>( GetPrefabPath( root, list, node.part ) ) ;
					Transform child	= contents.transform.Find( node.node ) ;

					if( child != null && PrefabUtility.GetCorrespondingObjectFromSource( child.gameObject ) != prefab )
					{
						UnityEngine.Object.DestroyImmediate( child.gameObject ) ;
						child = null ;
					}

					if( child == null )
					{
						child		= ( ( GameObject )PrefabUtility.InstantiatePrefab( prefab, contents.transform ) ).transform ;
						child.name	= node.node ;
					}

					child.SetLocalPositionAndRotation( ClipBuilder.ToPosition( node.position ), ClipBuilder.ToRotation( node.rotation ) ) ;
				}

				PrefabUtility.SaveAsPrefabAsset( contents, path ) ;
			}
			finally
			{
				PrefabUtility.UnloadPrefabContents( contents ) ;
			}
		}

		/// <summary>一覧からなくなった部品を外す。対象は、取り込んだ Prefab を使っている子だけとする。</summary>
		private static void RemoveOldNodes( string root, PartList.Part part, Transform parent )
		{
			for( int i = parent.childCount - 1 ; i >= 0 ; i -- )
			{
				GameObject child	= parent.GetChild( i ).gameObject ;
				string source		= PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot( child ) ?? "" ;

				if( source.StartsWith( $"{root}/Models/" ) && Array.Exists( part.assembly, _ => _.node == child.name ) == false )
				{
					UnityEngine.Object.DestroyImmediate( child ) ;
				}
			}
		}

		//-----------------------------------------------------------
		// アニメーション

		private static void UpdateClip( string root, PartList.Part part, PartList.Action action )
		{
			string path			= GetClipPath( root, action ) ;
			AnimationClip clip	= ClipBuilder.Build( $"{root}/{action.file}", part ) ;
			var current			= AssetDatabase.LoadAssetAtPath<AnimationClip>( path ) ;

			if( current == null )
			{
				EnsureFolder( path ) ;
				AssetDatabase.CreateAsset( clip, path ) ;
				return ;
			}

			// 参照が切れないよう、アセットはそのままにして中身だけを写す
			EditorUtility.CopySerialized( clip, current ) ;
			Save( current ) ;
			UnityEngine.Object.DestroyImmediate( clip ) ;
		}
	}
}
